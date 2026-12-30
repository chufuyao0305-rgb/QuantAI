"""Sealed out-of-sample reporting for training results.

Feature mining uses the first train segment. Parameter trials use validation
Rank IC. The test window is evaluation-only. Label rows that cross a segment
boundary are purged. Final test numbers must not be used to retune.
"""


def _trial_count(window):
    mining = 0
    tuning = window.get("tuning") or {}
    trials = tuning.get("trials") or []
    return mining, len(trials)


def build(engine_result, mining=None):
    windows = engine_result.get("windows") or []
    mining = mining if mining is not None else engine_result.get("mining")
    mining_trials = len((mining or {}).get("trials") or [])
    window_reports = []
    tuning_trials = 0
    for window in windows:
        tune = window.get("tuning") or {}
        n_tune = len(tune.get("trials") or [])
        tuning_trials += n_tune
        rows = window.get("rows") or {}
        purged = window.get("purged_rows")
        if isinstance(purged, dict):
            purged_total = sum(int(v or 0) for v in purged.values())
        else:
            purged_total = int(purged or 0)
        train_ic = (window.get("train_metrics") or {}).get("rank_ic_mean")
        valid_ic = (window.get("valid_metrics") or {}).get("rank_ic_mean")
        test_ic = (window.get("oos_metrics") or {}).get("rank_ic_mean")
        decay = None
        decay_reason = None
        if train_ic is None or test_ic is None:
            decay_reason = "RANK_IC_UNAVAILABLE"
        else:
            decay = float(train_ic) - float(test_ic)
        window_reports.append(dict(
            index=window.get("index"),
            train_rows=rows.get("train"), valid_rows=rows.get("valid"), test_rows=rows.get("test"),
            purged_rows=purged_total,
            train_rank_ic=train_ic, valid_rank_ic=valid_ic, test_rank_ic=test_ic,
            rank_ic_decay=decay, rank_ic_decay_reason=decay_reason,
            tuning_parameter=tune.get("parameter"), tuning_selected=tune.get("selected"),
            tuning_trials=n_tune,
            test_usage="evaluation_after_frozen_prediction_and_backtest; no_parameter_selection",
        ))
    sample = dict(
        windows=len(windows),
        train_rows=sum((w.get("rows") or {}).get("train") or 0 for w in windows),
        valid_rows=sum((w.get("rows") or {}).get("valid") or 0 for w in windows),
        test_rows=sum((w.get("rows") or {}).get("test") or 0 for w in windows),
        purged_rows=sum(item["purged_rows"] or 0 for item in window_reports),
    )
    multiple_testing = dict(
        mining_trials=mining_trials,
        tuning_trials=tuning_trials,
        total_trials=mining_trials + tuning_trials,
        note="Trial counts include every mining candidate and every validation parameter value. Test Rank IC is not used for selection.",
    )
    return dict(
        schema_version=1,
        feature_selection="first_train_segment_only; last_label_purged",
        param_selection="validation_rank_ic_only",
        final_test="sealed_evaluation_only",
        label_overlap="purge labels whose availability crosses the segment end",
        retune_from_test=False,
        sample=sample,
        windows=window_reports,
        multiple_testing=multiple_testing,
        combined_oos=engine_result.get("combined_oos"),
        policy=[
            "TRAIN_SELECTS_FEATURES",
            "VALID_SELECTS_PARAMETERS",
            "TEST_IS_SEALED",
            "NO_RETUNE_FROM_FINAL_TEST",
        ],
    )
