"""Lake-backed Qlib research run: dump -> Alpha158 -> rolling LightGBM -> TopK backtest -> reconcile.

Runs inside the isolated Qlib interpreter. Input directory (from lake_dataset_export):
bars.parquet, universe.parquet, manifest.json, plus config.json. Every artifact is written
to the output directory; result.json is a compact summary for the task result.
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

DUMP_FIELDS = ["open", "high", "low", "close", "volume", "amount", "factor", "limit_buy", "limit_sell"]
LABEL_EXPR = "Ref($open, -2) / Ref($open, -1) - 1"
LABEL_SEMANTICS = "signal after close t; buy at open t+1; return from open t+1 to open t+2"
MARKET = "lakeuniv"
DEFAULTS = dict(
    train_sessions=250, valid_sessions=60, test_sessions=60, warmup_sessions=60,
    topk=50, n_drop=5, account=10_000_000.0, open_cost=0.0005, close_cost=0.0015, min_cost=5.0,
    kernels=4, dump_workers=4, feature_chunk=300,
    lgbm=dict(loss="mse", colsample_bytree=0.8879, learning_rate=0.0421, subsample=0.8789,
              lambda_l1=205.6999, lambda_l2=580.9768, max_depth=8, num_leaves=210,
              num_threads=4, early_stopping_rounds=50, num_boost_round=1000, seed=42),
)


def log(stage, **fields):
    print(json.dumps(dict(stage=stage, t=round(time.time(), 1), **fields), ensure_ascii=False), flush=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump_provider(bars: pd.DataFrame, universe: pd.DataFrame, work: Path, dump_script: Path, workers: int) -> Path:
    csv_dir = work / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    for symbol, group in bars.groupby("instrument", sort=True):
        group.to_csv(csv_dir / f"{symbol}.csv", columns=["date", *DUMP_FIELDS], index=False)
    provider = work / "provider"
    done = subprocess.run([sys.executable, str(dump_script), "dump_all", "--data_path", str(csv_dir),
                           "--qlib_dir", str(provider), "--include_fields", ",".join(DUMP_FIELDS),
                           "--max_workers", str(workers)], capture_output=True, text=True, timeout=1800)
    if done.returncode:
        raise RuntimeError(f"QLIB_DUMP_FAILED: {done.stderr[-1500:]}")
    shutil.rmtree(csv_dir)
    lines = [f"{r.instrument}\t{r.start_date:%Y-%m-%d}\t{r.end_date:%Y-%m-%d}" for r in universe.itertuples()]
    (provider / "instruments" / f"{MARKET}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return provider


def load_features(spans: dict, exprs: list[str], names: list[str], cal: pd.DatetimeIndex, chunk: int):
    """Alpha158 + label in instrument chunks, cut to membership spans, stacked as float32.

    Computing the whole market in one D.features call needs several copies of the full
    matrix at once; chunking keeps the peak near twice the final feature matrix.
    """
    from qlib.data import D

    xs, ys, dts, insts = [], [], [], []
    ordered = sorted(spans)
    for i in range(0, len(ordered), chunk):
        sub = ordered[i:i + chunk]
        df = D.features(sub, exprs + [LABEL_EXPR], start_time=cal[0], end_time=cal[-1])
        df.columns = names + ["LABEL0"]
        inst = df.index.get_level_values("instrument").to_numpy()
        dt = df.index.get_level_values("datetime").to_numpy()
        keep = np.zeros(len(df), dtype=bool)
        for code in np.unique(inst):
            rows = inst == code
            for start, end in spans[code]:
                keep |= rows & (dt >= np.datetime64(start)) & (dt <= np.datetime64(end))
        xs.append(df[names].to_numpy(dtype=np.float32)[keep])
        ys.append(df["LABEL0"].to_numpy(dtype=np.float64)[keep])
        dts.append(dt[keep])
        insts.append(inst[keep])
        del df
        log("features_chunk", done=min(i + chunk, len(ordered)), total=len(ordered))
    dt, inst = np.concatenate(dts), np.concatenate(insts)
    order = np.lexsort((inst, dt))
    x = np.concatenate(xs)
    del xs
    x = x[order]
    index = pd.MultiIndex.from_arrays([pd.DatetimeIndex(dt[order]), inst[order]], names=["datetime", "instrument"])
    label = pd.Series(np.concatenate(ys)[order], index=index, name="LABEL0")
    cross_sectional(x, index.get_level_values("datetime").to_numpy())
    return pd.DataFrame(x, index=index, columns=names, copy=False), label


def cross_sectional(arr: np.ndarray, days: np.ndarray) -> None:
    """Per-session z-score with clipping, in place; uses only same-day information.

    Rows must be sorted by session; each session block is normalised on the array itself.
    """
    import warnings

    arr[~np.isfinite(arr)] = np.nan
    cuts = np.r_[0, np.flatnonzero(days[1:] != days[:-1]) + 1, len(days)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for a, b in zip(cuts[:-1], cuts[1:]):
            block = arr[a:b]
            mean = np.nanmean(block, axis=0)
            std = np.nanstd(block, axis=0, ddof=1)
            std[~(std > 0)] = np.nan
            block -= mean
            block /= std
    np.clip(arr, -5, 5, out=arr)
    np.nan_to_num(arr, copy=False, nan=0.0)


def rank_label(label: pd.Series) -> pd.Series:
    pct = label.groupby(level="datetime").rank(pct=True)
    return ((pct - 0.5) * 3.46).astype(np.float32)


def daily_ic(score: pd.Series, target: pd.Series) -> pd.DataFrame:
    df = pd.DataFrame({"s": score, "t": target}).dropna()
    rows = []
    for day, g in df.groupby(level="datetime"):
        if len(g) >= 20 and g.s.nunique() > 1 and g.t.nunique() > 1:
            rows.append((day, g.s.corr(g.t), g.s.corr(g.t, method="spearman")))
    return pd.DataFrame(rows, columns=["datetime", "ic", "rank_ic"]).set_index("datetime")


def ic_summary(ic: pd.DataFrame) -> dict:
    if ic.empty:
        return dict(days=0, ic_mean=None, rank_ic_mean=None, icir=None, rank_icir=None, ic_positive_ratio=None)
    std, rstd = ic.ic.std(), ic.rank_ic.std()
    return dict(days=int(len(ic)), ic_mean=round(float(ic.ic.mean()), 6), rank_ic_mean=round(float(ic.rank_ic.mean()), 6),
                icir=round(float(ic.ic.mean() / std), 4) if std > 0 else None,
                rank_icir=round(float(ic.rank_ic.mean() / rstd), 4) if rstd > 0 else None,
                ic_positive_ratio=round(float((ic.ic > 0).mean()), 4))


def rolling_windows(cal: pd.DatetimeIndex, cfg: dict) -> list[dict]:
    t, v, e, w = cfg["train_sessions"], cfg["valid_sessions"], cfg["test_sessions"], cfg["warmup_sessions"]
    out, start = [], w
    # Labels look two sessions ahead, so the last usable label day is len(cal) - 3.
    last = len(cal) - 3
    while start + t + v <= last:
        test_end = min(start + t + v + e - 1, last)
        out.append(dict(index=len(out), train=(start, start + t - 1), valid=(start + t, start + t + v - 1),
                        test=(start + t + v, test_end)))
        start += e
    return out


class _NoRecorder:
    """Per-epoch eval metrics go to the engine log; no MLflow store is involved."""

    def log_metrics(self, step=None, **metrics):
        pass


def train_windows(features, label_raw, label_rank, cal, windows, cfg, out: Path):
    import qlib.contrib.model.gbdt as gbdt
    from qlib.data.dataset import DatasetH
    from qlib.data.dataset.handler import DataHandlerLP

    gbdt.R = _NoRecorder()
    LGBModel = gbdt.LGBModel

    days = features.index.get_level_values("datetime")
    feat_cols = pd.MultiIndex.from_product([["feature"], features.columns])
    preds, window_rows = [], []
    for win in windows:
        # Purge the last two sessions of train/valid: their labels reach into the next segment.
        tr = (days >= cal[win["train"][0]]) & (days <= cal[win["train"][1] - 2])
        va = (days >= cal[win["valid"][0]]) & (days <= cal[win["valid"][1] - 2])
        te = (days >= cal[win["test"][0]]) & (days <= cal[win["test"][1]])
        keep = (tr | va) & label_rank.notna().to_numpy()
        frame = pd.DataFrame(features.to_numpy()[keep], index=features.index[keep], columns=feat_cols)
        frame[("label", "LABEL0")] = label_rank.to_numpy()[keep]
        ds = DatasetH(handler=DataHandlerLP.from_df(frame),
                      segments={"train": (cal[win["train"][0]], cal[win["train"][1] - 2]),
                                "valid": (cal[win["valid"][0]], cal[win["valid"][1] - 2])})
        test_frame = pd.DataFrame(features[te].to_numpy(), index=features[te].index, columns=feat_cols)
        infer = DatasetH(handler=DataHandlerLP.from_df(test_frame),
                         segments={"test": (cal[win["test"][0]], cal[win["test"][1]])})
        t0 = time.time()
        model = LGBModel(**cfg["lgbm"])
        model.fit(ds, verbose_eval=False)
        score = model.predict(infer).rename("score")
        model_path = out / "models" / f"window-{win['index']:02d}.txt"
        model_path.parent.mkdir(parents=True, exist_ok=True)
        model.model.save_model(str(model_path))
        score = score.reindex(features[te].index)
        if not np.isfinite(score.to_numpy()).all():
            raise RuntimeError("MODEL_SCORE_INVALID")
        ic = daily_ic(score, label_raw[te])
        gains = model.model.feature_importance(importance_type="gain")
        top = sorted(zip(features.columns, gains), key=lambda x: -x[1])[:10]
        row = dict(index=win["index"],
                   train=[str(cal[win["train"][0]].date()), str(cal[win["train"][1]].date())],
                   valid=[str(cal[win["valid"][0]].date()), str(cal[win["valid"][1]].date())],
                   test=[str(cal[win["test"][0]].date()), str(cal[win["test"][1]].date())],
                   rows=dict(train=int(tr.sum()), valid=int(va.sum()), test=int(te.sum())),
                   best_iteration=int(model.model.best_iteration or model.model.current_iteration()),
                   seconds=round(time.time() - t0, 1), model_sha256=sha256(model_path),
                   oos=ic_summary(ic), top_features=[dict(feature=f, gain=round(float(g), 2)) for f, g in top])
        window_rows.append(row)
        preds.append(score)
        del frame, ds, test_frame, infer, model
        log("window", **{k: row[k] for k in ("index", "test", "best_iteration", "seconds")}, rank_ic=row["oos"]["rank_ic_mean"])
    return pd.concat(preds).sort_index(), window_rows


def run_backtest(pred: pd.Series, bench: pd.Series, codes: list[str], cfg: dict):
    from qlib.backtest import backtest
    from qlib.contrib.strategy.signal_strategy import TopkDropoutStrategy

    class RecordingTopk(TopkDropoutStrategy):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.orders = []

        def post_exe_step(self, execute_result):
            for order, value, cost, price in execute_result:
                self.orders.append(dict(instrument=order.stock_id, date=order.start_time.normalize(),
                                        direction=int(order.direction), requested=float(order.amount),
                                        filled=float(order.deal_amount), factor=float(order.factor or np.nan),
                                        price=float(price), value=float(value), cost=float(cost)))

    signal_days = pred.index.get_level_values("datetime").unique().sort_values()
    strategy = RecordingTopk(signal=pred, topk=cfg["topk"], n_drop=cfg["n_drop"])
    portfolio, _ = backtest(
        start_time=signal_days[1], end_time=signal_days[-1], strategy=strategy, account=cfg["account"],
        benchmark=bench.loc[signal_days[1]:signal_days[-1]],
        executor={"class": "SimulatorExecutor", "module_path": "qlib.backtest.executor",
                  "kwargs": {"time_per_step": "day", "generate_portfolio_metrics": True}},
        exchange_kwargs=dict(freq="day", codes=codes, deal_price="open", trade_unit=100,
                             limit_threshold=("$limit_buy", "$limit_sell"),
                             open_cost=cfg["open_cost"], close_cost=cfg["close_cost"], min_cost=cfg["min_cost"]),
    )
    report, positions = portfolio["1day"]
    orders = pd.DataFrame(strategy.orders)
    return report, positions, orders


def reconcile(report: pd.DataFrame, orders: pd.DataFrame, bars: pd.DataFrame, cfg: dict) -> dict:
    """Independent re-simulation of cash and equity from fills and lake prices."""
    px = bars.set_index(["date", "instrument"])
    closes = px["close"].unstack("instrument").sort_index().ffill()
    fills = orders[orders.filled > 0].copy()
    key = list(zip(fills.date, fills.instrument))
    opens = px["open"].reindex(key).to_numpy()
    flags_buy = px["limit_buy"].reindex(key).to_numpy()
    flags_sell = px["limit_sell"].reindex(key).to_numpy()
    sign = np.where(fills.direction == 1, 1.0, -1.0)
    rate = np.where(fills.direction == 1, cfg["open_cost"], cfg["close_cost"])
    expected_cost = np.maximum(fills.value.to_numpy() * rate, cfg["min_cost"])
    raw_shares = fills.filled.to_numpy() * px["factor"].reindex(key).to_numpy()
    fills["lot_ok"] = np.isclose(np.round(raw_shares) % 100, 0) & np.isclose(raw_shares, np.round(raw_shares), atol=1e-3)
    checks = dict(
        fills=int(len(fills)),
        price_matches_lake_open=bool(np.allclose(fills.price.to_numpy(), opens, rtol=1e-6)),
        value_equals_price_times_shares=bool(np.allclose(fills.value.to_numpy(), fills.price.to_numpy() * fills.filled.to_numpy(), rtol=1e-6)),
        cost_matches_schedule=bool(np.allclose(fills.cost.to_numpy(), expected_cost, rtol=1e-6)),
        no_buy_at_limit_up=bool(not np.any((sign > 0) & (flags_buy > 0.5))),
        no_sell_at_limit_down=bool(not np.any((sign < 0) & (flags_sell > 0.5))),
        no_fill_on_suspended=bool(not np.isnan(opens).any()),
    )
    cash = cfg["account"]
    holdings: dict[str, float] = {}
    by_day = {d: g for d, g in fills.groupby("date")}
    max_rel = 0.0
    # Buys and partial sells must be whole 100-share raw lots. A full exit may be an odd lot:
    # hfq holdings keep adjusted shares fixed, so raw shares drift off the lot grid after
    # dividends, and the exchange accepts odd lots when the whole holding is sold.
    lot_violations, odd_lot_full_exits = 0, 0
    for day, row in report.iterrows():
        for f in by_day.get(day, pd.DataFrame()).itertuples():
            s = 1.0 if f.direction == 1 else -1.0
            held = holdings.get(f.instrument, 0.0)
            if not f.lot_ok:
                if s < 0 and abs(held - f.filled) <= 1e-6 * max(held, 1.0):
                    odd_lot_full_exits += 1
                else:
                    lot_violations += 1
            cash -= s * f.value + f.cost
            holdings[f.instrument] = held + s * f.filled
        value = sum(q * closes.at[day, inst] for inst, q in holdings.items() if abs(q) > 1e-9)
        max_rel = max(max_rel, abs(cash + value - row["account"]) / row["account"])
    checks["raw_lots_of_100"] = lot_violations == 0
    checks["lot_violations"] = lot_violations
    checks["odd_lot_full_exits"] = odd_lot_full_exits
    checks["equity_max_rel_diff"] = float(max_rel)
    checks["equity_reconciled"] = bool(max_rel < 1e-6)
    checks["passed"] = all(v for k, v in checks.items() if isinstance(v, bool))
    return checks


def performance(report: pd.DataFrame) -> dict:
    from qlib.contrib.evaluate import risk_analysis

    net = report["return"] - report["cost"]
    excess = net - report["bench"]
    def stats(series):
        r = risk_analysis(series, freq="day")["risk"]
        return {k: round(float(r.loc[k]), 6) for k in ("mean", "std", "annualized_return", "information_ratio", "max_drawdown")}
    equity = (1 + net).cumprod()
    yearly = {str(y): round(float((1 + g).prod() - 1), 6) for y, g in net.groupby(net.index.year)}
    yearly_bench = {str(y): round(float((1 + g).prod() - 1), 6) for y, g in report["bench"].groupby(report.index.year)}
    return dict(sessions=int(len(report)), start=str(report.index[0].date()), end=str(report.index[-1].date()),
                total_return=round(float(equity.iloc[-1] - 1), 6),
                benchmark_total_return=round(float((1 + report["bench"]).prod() - 1), 6),
                net=stats(net), excess=stats(excess), turnover_mean=round(float(report["turnover"].mean()), 6),
                cost_total_ratio=round(float(report["cost"].sum()), 6), yearly=yearly, yearly_benchmark=yearly_bench)


def run(input_dir: Path, output: Path) -> dict:
    t_start = time.time()
    cfg = {**DEFAULTS, **json.loads((input_dir / "config.json").read_text(encoding="utf-8"))}
    cfg["lgbm"] = {**DEFAULTS["lgbm"], **cfg.get("lgbm", {})}
    manifest = json.loads((input_dir / "manifest.json").read_text(encoding="utf-8"))
    for name, digest in manifest["files"].items():
        if sha256(input_dir / name) != digest:
            raise RuntimeError("LAKE_DATASET_CHANGED")
    bars = pd.read_parquet(input_dir / "bars.parquet")
    bars["date"] = pd.to_datetime(bars["date"])
    universe = pd.read_parquet(input_dir / "universe.parquet")
    universe["start_date"] = pd.to_datetime(universe["start_date"])
    universe["end_date"] = pd.to_datetime(universe["end_date"])
    log("loaded", rows=len(bars), instruments=int(bars.instrument.nunique()), intervals=len(universe))

    dump_script = Path(cfg["dump_script"])
    provider = dump_provider(bars, universe, output / "work", dump_script, cfg["dump_workers"])
    del bars
    log("dumped", seconds=round(time.time() - t_start, 1))

    import qlib
    from qlib.contrib.data.loader import Alpha158DL
    from qlib.data import D

    qlib.init(provider_uri=str(provider), region="cn", kernels=cfg["kernels"], expression_cache=None,
              dataset_cache=None)
    cal = pd.DatetimeIndex(D.calendar(start_time=manifest["start_date"], end_time=manifest["end_date"]))
    exprs, names = Alpha158DL.get_feature_config()
    spans = D.list_instruments(D.instruments(MARKET), start_time=cal[0], end_time=cal[-1], as_list=False)
    features, label_raw = load_features(spans, exprs, names, cal, cfg["feature_chunk"])
    label_rank = rank_label(label_raw)
    log("features", rows=len(features), features=features.shape[1], seconds=round(time.time() - t_start, 1))

    windows = rolling_windows(cal, cfg)
    if not windows:
        raise RuntimeError("ROLLING_OUT_OF_COVERAGE")
    pred, window_rows = train_windows(features, label_raw, label_rank, cal, windows, cfg, output)
    pred_frame = pred.to_frame()
    pred_frame["label"] = label_raw.reindex(pred.index)
    pred_frame.to_parquet(output / "predictions.parquet")
    oos = ic_summary(daily_ic(pred, label_raw.reindex(pred.index)))
    log("trained", windows=len(window_rows), oos_rank_ic=oos["rank_ic_mean"], seconds=round(time.time() - t_start, 1))

    member = pd.Series(1.0, index=features.index)
    feature_count = int(features.shape[1])
    del features, label_rank
    bars = pd.read_parquet(input_dir / "bars.parquet")
    bars["date"] = pd.to_datetime(bars["date"])
    close = bars.set_index(["date", "instrument"])["close"].unstack("instrument").sort_index()
    ret = close.pct_change(fill_method=None).stack().rename("ret")
    ret.index.names = ["datetime", "instrument"]
    bench = ret.reindex(member.index).groupby(level="datetime").mean().fillna(0.0)
    bench.to_frame("equal_weight_universe_close_to_close").to_parquet(output / "benchmark.parquet")
    codes = sorted(bars.instrument.unique())
    report, positions, orders = run_backtest(pred, bench, codes, cfg)
    report.to_parquet(output / "report.parquet")
    orders.to_parquet(output / "orders.parquet")
    log("backtested", sessions=len(report), orders=len(orders), seconds=round(time.time() - t_start, 1))

    recon = reconcile(report, orders, bars, cfg)
    perf = performance(report)
    log("reconciled", passed=recon["passed"], max_rel=recon["equity_max_rel_diff"])

    import importlib.metadata
    import platform
    summary = dict(
        kind="lake_research_run", schema_version=1, engine="Qlib", external_calls=0,
        dataset=dict(version=manifest["version"], start_date=manifest["start_date"], end_date=manifest["end_date"],
                     rows=manifest["rows"], universe=manifest["universe"], restrictions=manifest["restrictions"]),
        config={k: cfg[k] for k in ("train_sessions", "valid_sessions", "test_sessions", "warmup_sessions",
                                     "topk", "n_drop", "account", "open_cost", "close_cost", "min_cost", "lgbm")},
        features=dict(set="alpha158", count=feature_count, processing="per-session z-score, clip +-5, fill 0"),
        label=dict(expression=LABEL_EXPR, semantics=LABEL_SEMANTICS, training_target="per-session rank, centred"),
        windows=window_rows, oos=oos, backtest=perf, reconciliation=recon,
        benchmark="equal-weight close-to-close return of current universe members",
        execution=dict(deal_price="open", trade_unit="100 raw shares", limit_rule="open at board limit blocks the side",
                       suspension="no bar -> untradable"),
        packages={n: importlib.metadata.version(n) for n in ("pyqlib", "lightgbm", "pandas", "numpy")},
        python=platform.python_version(), seconds=round(time.time() - t_start, 1),
        artifacts={p.name: dict(sha256=sha256(p), bytes=p.stat().st_size)
                   for p in sorted(output.glob("*.parquet"))},
    )
    (output / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result = run(args.input.resolve(), args.output.resolve())
    print(json.dumps(dict(done=True, seconds=result["seconds"], passed=result["reconciliation"]["passed"])))
