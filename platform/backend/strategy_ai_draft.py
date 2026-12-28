"""GAP-12: AI-assisted declarative strategy drafting and backtest diagnosis loop.

Safety guarantees:
- Only produces declarative `dsl_rules` parameters validated by `strategy_dsl.validate_params`
  (zero eval/exec, strict indicator/operator whitelist, finite numbers only).
- Drafts and optimization suggestions NEVER auto-persist; callers must explicitly confirm
  and submit via `POST /api/v1/strategies`.
- Backtest diagnosis always anchors on deterministic, unmodified `observed_metrics` from
  persisted backtest task results.
"""
from contextlib import contextmanager
from decimal import Decimal
import json
import os
import re
from typing import Literal
from uuid import uuid4

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import live_model_budget
import strategy_dsl
from live_model_budget import MODEL

DIAGNOSE_INPUT_LIMIT = 8192
DIAGNOSE_OUTPUT_LIMIT = 1024


def _unwrap_metric(val) -> float | None:
    if isinstance(val, dict):
        val = val.get('value')
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


class DraftRequest(BaseModel, extra='forbid'):
    prompt: str = Field(min_length=2, max_length=1000)
    name: str | None = Field(default=None, max_length=80)
    # `rules` is a keyword template, not model output; it is labelled as such.
    mode: Literal['rules', 'live'] = 'live'


class DiagnoseRequest(BaseModel, extra='forbid'):
    # `rules` diagnoses the persisted metrics deterministically; `live` adds DeepSeek commentary on top.
    mode: Literal['rules', 'live'] = 'rules'
    goal: str | None = Field(default=None, max_length=300)


def _validation_report(params: dict) -> dict:
    validated = strategy_dsl.validate_params(params)
    return dict(
        valid=True,
        safe_no_exec=True,
        entry_rule_count=len(validated['entry_rules']),
        exit_rule_count=len(validated['exit_rules']),
        checks=[
            'schema_strict_extra_forbid',
            'indicator_whitelist_verified',
            'operator_whitelist_verified',
            'finite_numeric_bounds_verified',
            'no_eval_or_exec',
        ],
    ), validated


def _extract_pct(prompt: str, keywords: tuple[str, ...]) -> float | None:
    for kw in keywords:
        m = re.search(rf'{kw}\s*[:：]?\s*(\d+(?:\.\d+)?)\s*%', prompt, re.IGNORECASE)
        if m:
            return round(float(m.group(1)) / 100.0, 4)
    return None


def _extract_int(prompt: str, patterns: tuple[str, ...], low: int, high: int) -> int | None:
    for pat in patterns:
        m = re.search(pat, prompt, re.IGNORECASE)
        if m:
            val = int(m.group(1))
            if low <= val <= high:
                return val
    return None


def _rules_draft(prompt: str, name: str | None) -> dict:
    text_low = prompt.lower()
    entry_rules: list[dict] = []
    exit_rules: list[dict] = []
    rationale: list[str] = []
    warnings: list[str] = []

    # 1. Momentum / trend rules
    if any(k in text_low for k in ('动量', 'momentum', '强势', '趋势', '上涨', '涨幅')):
        entry_rules.append(dict(indicator='return_5', op='gt', value=0.02))
        rationale.append('检测到动量/趋势偏好：添加 5 日涨幅 > 2% (return_5 > 0.02)。')
    if any(k in text_low for k in ('均线', 'ma', '金叉', '多头')):
        entry_rules.append(dict(indicator='ma_ratio_5_20', op='gt', value=0.0))
        rationale.append('检测到均线多头偏好：添加 5 日/20 日均线比 > 0 (ma_ratio_5_20 > 0)。')

    # 2. Value / fundamental rules
    if any(k in text_low for k in ('低估值', '低pe', 'pe', '市盈率', '价值', 'value')):
        pe_cap = _extract_int(prompt, (r'pe[^0-9]{0,6}(\d+)', r'市盈率[^0-9]{0,6}(\d+)'), 5, 100) or 25
        entry_rules.append(dict(indicator='pe_ttm', op='lt', value=float(pe_cap)))
        rationale.append(f'检测到低估值/价值偏好：添加 PE_TTM < {pe_cap}。')
    if any(k in text_low for k in ('pb', '市净率', '破净')):
        pb_cap = 1.0 if '破净' in text_low else 3.0
        entry_rules.append(dict(indicator='pb_mrq', op='lt', value=pb_cap))
        rationale.append(f'检测到市净率偏好：添加 PB_MRQ < {pb_cap}。')
    if any(k in text_low for k in ('roe', '净资产收益率', '高盈利', '质量')):
        roe_floor = _extract_pct(prompt, ('roe', '净资产收益率')) or 0.10
        entry_rules.append(dict(indicator='roe', op='gt', value=roe_floor))
        rationale.append(f'检测到盈利质量偏好：添加 ROE > {roe_floor * 100:.1f}% (按公告日 PIT 生效)。')
    if any(k in text_low for k in ('成长', '利润增长', '盈利增长', '净利同比', 'yoy')):
        yoy_floor = _extract_pct(prompt, ('增长', '同比', 'yoy')) or 0.10
        entry_rules.append(dict(indicator='net_profit_yoy', op='gt', value=yoy_floor))
        rationale.append(f'检测到成长因子偏好：添加净利润同比 > {yoy_floor * 100:.1f}%。')
    if any(k in text_low for k in ('低负债', '负债率', '稳健财务')):
        debt_cap = _extract_pct(prompt, ('负债率', '负债')) or 0.60
        entry_rules.append(dict(indicator='debt_to_assets', op='lt', value=debt_cap))
        rationale.append(f'检测到财务稳健偏好：添加资产负债率 < {debt_cap * 100:.1f}%。')

    # 3. RSI / mean reversion
    if any(k in text_low for k in ('超卖', '反弹', '反转', 'rsi', '均值回归', 'oversold')):
        entry_rules.append(dict(indicator='rsi_14', op='lt', value=35.0))
        exit_rules.append(dict(indicator='rsi_14', op='gt', value=75.0))
        rationale.append('检测到超卖/均值回归偏好：入场 RSI(14) < 35，出场 RSI(14) > 75。')

    # 4. Volume & volatility filters
    if any(k in text_low for k in ('放量', '成交量', 'volume')):
        entry_rules.append(dict(indicator='volume_ratio_5', op='gt', value=1.2))
        rationale.append('检测到放量偏好：添加 5 日量比 > 1.2 (volume_ratio_5 > 1.2)。')
    if any(k in text_low for k in ('低波动', '稳健', '低回撤', 'low vol', 'volatility')):
        entry_rules.append(dict(indicator='volatility_5', op='lt', value=0.03))
        rationale.append('检测到低波动/稳健偏好：添加 5 日波动率 < 3% (volatility_5 < 0.03)。')

    if not entry_rules:
        entry_rules = [
            dict(indicator='return_5', op='gt', value=0.0),
            dict(indicator='rsi_14', op='lt', value=75.0),
        ]
        warnings.append('未在自然语言描述中匹配到特定因子关键词，已生成默认“5日正动量 + 防过热 RSI”安全模板，请审阅后再确认保存。')

    # 5. Logic, ranking, position & risk controls
    entry_logic = 'any' if any(k in text_low for k in ('任意', '满足其一', '或者', ' or ', 'any')) else 'all'
    if any(r['indicator'] == 'pe_ttm' for r in entry_rules):
        rank_by, rank_order = 'pe_ttm', 'asc'
    elif any(r['indicator'] == 'pb_mrq' for r in entry_rules):
        rank_by, rank_order = 'pb_mrq', 'asc'
    elif any(r['indicator'] == 'rsi_14' for r in entry_rules) and len(entry_rules) == 1:
        rank_by, rank_order = 'rsi_14', 'asc'
    elif any(r['indicator'] == 'ma_ratio_5_20' for r in entry_rules):
        rank_by, rank_order = 'ma_ratio_5_20', 'desc'
    else:
        rank_by, rank_order = 'return_5', 'desc'

    top_n = _extract_int(prompt, (r'top\s*[_ ]?\s*(\d+)', r'前\s*(\d+)\s*只', r'持仓\s*(\d+)\s*只', r'(\d+)\s*只股票'), 1, 20) or 3
    hold_days = _extract_int(prompt, (r'hold\s*[_ ]?\s*(\d+)', r'持有\s*(\d+)\s*[天日]', r'调仓\s*(\d+)\s*[天日]', r'(\d+)\s*[天日]调仓'), 1, 60) or 5
    stop_loss = _extract_pct(prompt, ('止损', 'stop[_ ]?loss'))
    take_profit = _extract_pct(prompt, ('止盈', 'take[_ ]?profit'))
    if stop_loss is None and any(k in text_low for k in ('止损', '风控', '稳健', '低回撤')):
        stop_loss = 0.08
    if stop_loss is not None:
        stop_loss = min(max(stop_loss, 0.01), 0.5)
    if take_profit is not None:
        take_profit = min(max(take_profit, 0.02), 2.0)

    max_weight = round(min(0.5, max(0.1, round(1.0 / max(top_n, 2), 2))), 2)
    raw_params = dict(
        entry_logic=entry_logic,
        entry_rules=entry_rules[:8],
        exit_rules=exit_rules[:8],
        rank_by=rank_by,
        rank_order=rank_order,
        top_n=top_n,
        hold_days=hold_days,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        max_position_weight=max_weight,
    )
    validation, validated = _validation_report(raw_params)
    draft_name = (name or '').strip() or f'AI DSL Draft ({rank_by} top{top_n})'
    return dict(
        name=draft_name[:80],
        kind='dsl_rules',
        params=validated,
        validation=validation,
        rationale=rationale or ['采用默认安全动量与 RSI 过滤规则。'],
        warnings=warnings,
        requires_confirmation=True,
        engine_mode='rules',
        prompt=prompt,
    )


@contextmanager
def _ledger(db):
    """Short independent transaction so ledger rows survive the caller's rollback and no lock spans the HTTP call."""
    try:
        with db.engine.begin() as tx:
            tx.execute(text("SET LOCAL lock_timeout = '5s'"))
            yield tx
    except OperationalError:
        raise ValueError('LIVE_MODEL_LEDGER_BUSY') from None


def _call_deepseek_json(system_prompt: str, user_payload: dict, db=None, *, space=None, user=None,
                        source: str = 'strategy_ai') -> tuple[dict, dict | None, str | None]:
    """Call DeepSeek in JSON mode under the shared ledger.

    With `space` and `user` the call is also bounded by the workspace research budget;
    with `space` only it is attributed to the workspace and bounded by the global cap.
    """
    token = os.environ.get('DEEPSEEK_API_KEY')
    if os.environ.get('QUANTAI_LIVE_MODELS_ENABLED') != '1' or not token:
        raise ValueError('DEEPSEEK_DISABLED')
    import model_catalog
    import research_budgets
    url = model_catalog.base_url() + '/chat/completions'
    call_id = uuid4()
    reservation_id = None
    if db is not None:
        with _ledger(db) as tx:
            if space is not None and user is not None:
                reservation_id = research_budgets.reserve_live_call(
                    tx, space, user, call_id, DIAGNOSE_OUTPUT_LIMIT, f'{source}:{call_id}',
                    input_limit=DIAGNOSE_INPUT_LIMIT, source=source)
            else:
                live_model_budget.reserve(tx, call_id, DIAGNOSE_OUTPUT_LIMIT, input_limit=DIAGNOSE_INPUT_LIMIT,
                                          space=space, source=source)

    def release():
        if db is not None:
            with _ledger(db) as tx:
                research_budgets.release_live_call(tx, space, reservation_id, call_id)

    try:
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                url,
                headers={'Authorization': f'Bearer {token}'},
                json=dict(
                    model=MODEL,
                    max_tokens=DIAGNOSE_OUTPUT_LIMIT,
                    response_format={'type': 'json_object'},
                    thinking={'type': 'disabled'},
                    messages=[
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': json.dumps(user_payload, ensure_ascii=False)},
                    ],
                ),
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        release()
        code = {
            401: 'DEEPSEEK_KEY_REJECTED',
            402: 'DEEPSEEK_BALANCE_REQUIRED',
            429: 'DEEPSEEK_RATE_LIMITED',
        }.get(exc.response.status_code, 'DEEPSEEK_FAILED')
        raise ValueError(code) from None
    except httpx.HTTPError:
        release()
        raise ValueError('AI_DRAFT_INVALID') from None

    # The provider accepted the request: from here on the call is charged, never released.
    try:
        payload = response.json()
    except ValueError:
        payload = None
    raw_usage = payload.get('usage') if isinstance(payload, dict) else None
    usage = None
    if isinstance(raw_usage, dict):
        in_tok = raw_usage.get('prompt_tokens')
        out_tok = raw_usage.get('completion_tokens')
        if isinstance(in_tok, int) and isinstance(out_tok, int) and in_tok > 0 and out_tok > 0:
            usage = dict(inputTokens=in_tok, outputTokens=out_tok)
    if db is not None:
        with _ledger(db) as tx:
            actual_cost = research_budgets.settle_live_call(
                tx, space, reservation_id, call_id, usage or {}, DIAGNOSE_OUTPUT_LIMIT)
    elif usage is not None:
        actual_cost = str(live_model_budget.peak_cost(usage['inputTokens'], usage['outputTokens']))
    else:
        actual_cost = str(live_model_budget.maximum_cost(DIAGNOSE_OUTPUT_LIMIT, input_limit=DIAGNOSE_INPUT_LIMIT))
    try:
        parsed = json.loads(payload['choices'][0]['message']['content'])
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError('AI_DRAFT_INVALID') from None
    return parsed, usage, actual_cost


def _sanitize_dsl_params(raw: dict) -> dict:
    allowed_keys = {
        'entry_logic', 'entry_rules', 'exit_rules', 'rank_by', 'rank_order',
        'top_n', 'hold_days', 'stop_loss_pct', 'take_profit_pct', 'max_position_weight',
    }
    cleaned = {k: v for k, v in raw.items() if k in allowed_keys}
    for int_key in ('top_n', 'hold_days'):
        if int_key in cleaned and isinstance(cleaned[int_key], (int, float)) and not isinstance(cleaned[int_key], bool):
            cleaned[int_key] = int(round(cleaned[int_key]))
    for rules_key in ('entry_rules', 'exit_rules'):
        if isinstance(cleaned.get(rules_key), list):
            cleaned[rules_key] = [
                {k: r[k] for k in ('indicator', 'op', 'value') if k in r}
                for r in cleaned[rules_key]
                if isinstance(r, dict)
            ]
    return cleaned


def generate_draft(body: DraftRequest, db=None, *, space=None, user=None) -> dict:
    if body.mode == 'rules':
        return _rules_draft(body.prompt, body.name)
    sys_msg = (
        '你是量化策略 DSL 生成器。严格输出 JSON 对象，顶层仅包含 name(字符串), params(对象), rationale(字符串数组), warnings(字符串数组)。'
        'params 必须严格符合以下结构：'
        '{"entry_logic":"all"|"any","entry_rules":[{"indicator":...,"op":...,"value":数值}],'
        '"exit_rules":[{"indicator":...,"op":...,"value":数值}],"rank_by":...,"rank_order":"desc"|"asc",'
        '"top_n":整数(1..20),"hold_days":整数(1..60),"stop_loss_pct":小数(0.01..0.5或null),'
        '"take_profit_pct":小数(0.02..2.0或null),"max_position_weight":小数(0.05..1.0)}。'
        f'仅允许指标 {list(strategy_dsl.INDICATORS)}，排序指标 {list(strategy_dsl.RANK_INDICATORS)}，'
        f'操作符 {list(strategy_dsl.OPS)}。禁止输出任何代码或额外字段。'
    )
    raw, usage, actual_amount = _call_deepseek_json(sys_msg, dict(prompt=body.prompt, preferred_name=body.name), db=db,
                                                    space=space, user=user, source='strategy_draft')
    if not isinstance(raw, dict) or not isinstance(raw.get('params'), dict):
        raise ValueError('AI_DRAFT_INVALID')
    try:
        validation, validated = _validation_report(_sanitize_dsl_params(raw['params']))
    except Exception:
        raise ValueError('AI_DRAFT_INVALID') from None
    draft_name = (body.name or str(raw.get('name') or '')).strip() or 'AI Live DSL Draft'
    return dict(
        name=draft_name[:80],
        kind='dsl_rules',
        params=validated,
        validation=validation,
        rationale=[str(x) for x in (raw.get('rationale') or [])][:6],
        warnings=[str(x) for x in (raw.get('warnings') or [])][:6],
        requires_confirmation=True,
        engine_mode='live',
        prompt=body.prompt,
        usage=usage,
        actual_amount=actual_amount,
    )


def _base_dsl_from_strategy(strategy: dict) -> dict:
    kind = strategy.get('kind')
    params = strategy.get('params') or {}
    if kind == 'dsl_rules':
        return strategy_dsl.validate_params(params)
    if kind == 'valuation_value':
        field = params.get('field', 'pe_ttm')
        ind = field if field in ('pe_ttm', 'pb_mrq') else 'pe_ttm'
        top_n = max(1, min(20, int(params.get('top_n', 3))))
        max_w = round(min(0.5, max(0.05, round(1.5 / max(top_n, 2), 2))), 2)
        return strategy_dsl.validate_params(dict(
            entry_logic='all',
            entry_rules=[dict(indicator=ind, op='gt', value=0.0)],
            exit_rules=[],
            rank_by=ind,
            rank_order='asc',
            top_n=top_n,
            hold_days=max(1, min(60, int(params.get('hold_days', 5)))),
            stop_loss_pct=None,
            take_profit_pct=None,
            max_position_weight=max_w,
        ))
    return strategy_dsl.validate_params(dict(
        entry_logic='all',
        entry_rules=[dict(indicator='return_5', op='gt', value=0.0)],
        exit_rules=[],
        rank_by='return_5',
        rank_order='desc',
        top_n=3,
        hold_days=max(1, min(60, int(params.get('window', 5)))),
        stop_loss_pct=None,
        take_profit_pct=None,
        max_position_weight=0.5,
    ))


def diagnose_backtest(db, space, user, task_id, body: DiagnoseRequest) -> dict:
    import tasks
    rows = tasks.read(db, space, user, task_id)
    if not rows or rows[0].get('operation') != 'backtest':
        raise ValueError('BACKTEST_MISSING')
    item = rows[0]
    if item.get('status') != 'succeeded' or not isinstance(item.get('result'), dict):
        raise ValueError('BACKTEST_NOT_SUCCEEDED')

    res = item['result']
    metrics = res.get('metrics') or {}
    std = ((res.get('standard_metrics') or {}).get('values')) or {}
    bench = res.get('benchmark') or {}
    recon = res.get('reconciliation') or {}
    strategy = res.get('strategy') or {}
    blocked = res.get('blocked_orders') or []

    ret = _unwrap_metric(metrics.get('return_rate'))
    if ret is None:
        ret = _unwrap_metric(std.get('total_return'))
    mdd = _unwrap_metric(std.get('max_drawdown'))
    sharpe = _unwrap_metric(std.get('sharpe'))
    if sharpe is None:
        sharpe = _unwrap_metric(std.get('sharpe_ratio'))
    win_rate = _unwrap_metric(std.get('win_rate'))
    ann_ret = _unwrap_metric(std.get('annual_return'))
    vol = _unwrap_metric(std.get('volatility'))
    turnover_total = _unwrap_metric(std.get('turnover_total'))
    total_fees = _unwrap_metric(std.get('total_fees'))
    bench_ret = _unwrap_metric(metrics.get('benchmark_total_return'))
    if bench_ret is None:
        bench_ret = _unwrap_metric(bench.get('total_return'))
    excess_ret = _unwrap_metric(metrics.get('excess_return'))
    if excess_ret is None and ret is not None and bench_ret is not None:
        excess_ret = round(ret - bench_ret, 6)
    initial_cash = _unwrap_metric(metrics.get('initial_cash')) or _unwrap_metric((res.get('execution') or {}).get('initial_cash')) or 100000.0
    fee_ratio = round(total_fees / initial_cash, 6) if (total_fees is not None and initial_cash > 0) else None
    recon_passed = recon.get('passed') if isinstance(recon, dict) and 'passed' in recon else None

    observed = dict(
        return_rate=metrics.get('return_rate'),
        annual_return=ann_ret,
        volatility=vol,
        max_drawdown=mdd,
        sharpe_ratio=sharpe,
        win_rate=win_rate,
        turnover_total=turnover_total,
        total_fees=total_fees,
        fee_to_initial_ratio=fee_ratio,
        benchmark_total_return=bench_ret,
        excess_return=excess_ret,
        orders=int(metrics.get('orders') or 0),
        sessions=int(metrics.get('sessions') or 0),
        blocked_orders=len(blocked),
        reconciliation_passed=recon_passed,
        equity_max_rel_diff=recon.get('equity_max_rel_diff') if isinstance(recon, dict) else None,
        strategy_id=strategy.get('id'),
        strategy_name=strategy.get('name') or 'Strategy',
        strategy_kind=strategy.get('kind') or 'unknown',
    )

    base = _base_dsl_from_strategy(strategy)
    tuned = json.loads(json.dumps(base))
    diagnosis: list[dict] = []

    orders = observed['orders']
    sessions = max(1, observed['sessions'])

    if recon_passed is False:
        diagnosis.append(dict(
            code='RECONCILIATION_FAILED',
            severity='high',
            summary='独立账本对账未通过，需优先排查成交价、复权因子与整手/T+1约束，再评估收益指标。',
            evidence=f"passed=False, equity_max_rel_diff={observed['equity_max_rel_diff']}",
        ))

    if orders == 0:
        diagnosis.append(dict(
            code='NO_TRADES_EXECUTED',
            severity='high',
            summary='回测期间未产生任何成交订单，入场条件可能过严或数据窗口不足。',
            evidence=f'orders=0, sessions={sessions}',
        ))
        tuned['entry_logic'] = 'any'
        tuned['entry_rules'] = [dict(indicator='return_5', op='gt', value=-0.02)]
    else:
        if (fee_ratio is not None and fee_ratio >= 0.05) or (turnover_total is not None and turnover_total >= 30.0) or orders > sessions * 0.6:
            fee_ev = f'orders={orders}, sessions={sessions}'
            if turnover_total is not None:
                fee_ev += f', turnover={turnover_total:.2f}x'
            if total_fees is not None and fee_ratio is not None:
                fee_ev += f', fees={total_fees:.2f} ({fee_ratio * 100:.2f}% of capital)'
            diagnosis.append(dict(
                code='HIGH_TURNOVER',
                severity='high' if (fee_ratio is not None and fee_ratio >= 0.10) else 'medium',
                summary='交易换手与手续费磨损显著，A 股双边佣金与印花税严重侵蚀净值；建议显著延长持有周期（如 15–20 个交易日）以降低换手。',
                evidence=fee_ev,
            ))
            tuned['hold_days'] = min(60, max(int(tuned['hold_days']) + 5, 20 if (fee_ratio or 0) >= 0.10 else int(tuned['hold_days']) + 5))
        if mdd is not None and abs(mdd) > 0.12:
            diagnosis.append(dict(
                code='HIGH_DRAWDOWN',
                severity='high',
                summary='最大回撤偏高，建议启用或收紧止损并降低单票集中度。',
                evidence=f'max_drawdown={mdd:.4f}',
            ))
            tuned['stop_loss_pct'] = min(tuned.get('stop_loss_pct') or 0.08, 0.08)
            tuned['max_position_weight'] = round(min(float(tuned.get('max_position_weight', 0.5)), 0.35), 2)
        if excess_ret is not None and excess_ret < -0.05:
            diagnosis.append(dict(
                code='UNDERPERFORM_BENCHMARK',
                severity='high',
                summary='策略大幅跑输等权/指数基准，建议增加趋势或估值过滤，并避免在弱势行情中高频换手。',
                evidence=f'return_rate={ret:.4f}, benchmark={bench_ret:.4f}, excess={excess_ret:+.4f}',
            ))
            if not any(r['indicator'] == 'ma_ratio_5_20' for r in tuned['entry_rules']) and len(tuned['entry_rules']) < 8:
                tuned['entry_rules'].append(dict(indicator='ma_ratio_5_20', op='gt', value=0.0))
        elif ret is not None and ret < 0:
            if excess_ret is not None and excess_ret > 0.05:
                diagnosis.append(dict(
                    code='DEFENSIVE_OUTPERFORMANCE',
                    severity='info',
                    summary='区间绝对收益为负但显著跑赢下行基准，体现出防御抗跌特征；可增加趋势止损保护以进一步收窄下行回撤。',
                    evidence=f'return_rate={ret:.4f}, benchmark={bench_ret:.4f}, excess={excess_ret:+.4f}',
                ))
            else:
                diagnosis.append(dict(
                    code='NEGATIVE_RETURN',
                    severity='high',
                    summary='区间收益为负，建议增加均线多头趋势过滤以回避下行阶段。',
                    evidence=f'return_rate={ret:.4f}',
                ))
                if not any(r['indicator'] == 'ma_ratio_5_20' for r in tuned['entry_rules']) and len(tuned['entry_rules']) < 8:
                    tuned['entry_rules'].append(dict(indicator='ma_ratio_5_20', op='gt', value=0.0))
            if tuned.get('stop_loss_pct') is None:
                tuned['stop_loss_pct'] = 0.08
        if observed['blocked_orders'] > 0:
            diagnosis.append(dict(
                code='LIMIT_BLOCKED_ORDERS',
                severity='medium',
                summary='存在涨跌停或交易约束拦截订单，建议增加 RSI 防追高过滤并适度分散持仓。',
                evidence=f'blocked_orders={observed["blocked_orders"]}',
            ))
            if not any(r['indicator'] == 'rsi_14' for r in tuned['entry_rules']) and len(tuned['entry_rules']) < 8:
                tuned['entry_rules'].append(dict(indicator='rsi_14', op='lt', value=80.0))
            tuned['top_n'] = min(20, int(tuned['top_n']) + 1)

    if not diagnosis:
        diagnosis.append(dict(
            code='HEALTHY_BASELINE',
            severity='info',
            summary='回测交易、超额收益与回撤处于健康区间，建议补充止盈/止损保护做多周期样本外稳健性对比。',
            evidence=f'return_rate={ret}, max_drawdown={mdd}, orders={orders}',
        ))
        if tuned.get('stop_loss_pct') is None:
            tuned['stop_loss_pct'] = 0.10
        if tuned.get('take_profit_pct') is None:
            tuned['take_profit_pct'] = 0.25

    usage = None
    actual_amount = None
    if body.mode == 'live':
        sys_msg = (
            '你是 A 股量化回测复盘与策略优化专家。严格基于提供的确定性 observed_metrics（收益、基准、超额、波动、最大回撤、夏普、换手、手续费、对账结果）进行复盘，'
            '绝对禁止编造或篡改任何 observed_metrics 数值。'
            '输出 JSON 对象: {"params": {...}, "diagnosis_note": "200字以内中文复盘要点（含归因、风险与改进理由）"}。'
            f'params 仅允许指标 {list(strategy_dsl.INDICATORS)}，排序指标 {list(strategy_dsl.RANK_INDICATORS)}，操作符 {list(strategy_dsl.OPS)}，'
            'top_n 1..20，hold_days 1..60，stop_loss_pct 0.01..0.5 或 null，take_profit_pct 0.02..2.0 或 null，max_position_weight 0.05..1.0。'
        )
        raw, usage, actual_amount = _call_deepseek_json(
            sys_msg,
            dict(observed_metrics=observed, current_dsl=base, rule_tuned_dsl=tuned, goal=body.goal),
            db=db, space=space, user=user, source='backtest_diagnosis',
        )
        if isinstance(raw, dict) and isinstance(raw.get('params'), dict):
            try:
                candidate = strategy_dsl.validate_params(_sanitize_dsl_params(raw['params']))
                tuned = candidate
            except Exception:
                diagnosis.append(dict(
                    code='LLM_PARAMS_FALLBACK',
                    severity='info',
                    summary='大模型给出的部分 DSL 参数超出白名单约束，已自动回退至通过安全校验的规则调优参数。',
                    evidence='strict_dsl_guard',
                ))
        if isinstance(raw, dict) and raw.get('diagnosis_note'):
            diagnosis.append(dict(
                code='LLM_INSIGHT',
                severity='info',
                summary=str(raw['diagnosis_note'])[:450],
                evidence=f'model={MODEL}',
            ))

    validation, validated = _validation_report(tuned)
    suggested_name = f"{observed['strategy_name']} (AI Opt)"[:80]
    return dict(
        backtest_task_id=str(task_id),
        observed_metrics=observed,
        diagnosis=diagnosis,
        suggested_draft=dict(
            name=suggested_name,
            kind='dsl_rules',
            params=validated,
            validation=validation,
            requires_confirmation=True,
            source_backtest_id=str(task_id),
        ),
        engine_mode=body.mode,
        usage=usage,
        actual_amount=actual_amount,
    )


def _clamp_int(val, low: int, high: int, fallback: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, n))


def diagnose_lake_research(db, space, user, task_id, body: DiagnoseRequest) -> dict:
    """AI-assisted diagnosis & parameter tuning for a completed `lake_research` run.

    Anchors strictly on persisted deterministic `result` metrics (OOS IC/ICIR,
    rolling window stability, turnover/cost drag, and independent ledger reconciliation).
    Never auto-submits a new run.
    """
    row = db.execute(
        text(
            "SELECT t.id, t.status, tr.payload AS result, r.config AS run_config "
            "FROM tasks t LEFT JOIN task_results tr ON tr.task_id=t.id "
            "LEFT JOIN lake_research_runs r ON r.task_id=t.id "
            "WHERE t.id=:id AND t.workspace_id=:space AND t.operation='lake_research'"
        ),
        dict(id=task_id, space=space),
    ).first()
    if row is None:
        raise ValueError('LAKE_RESEARCH_MISSING')
    if row.status != 'succeeded' or not row.result:
        raise ValueError('LAKE_RESEARCH_NOT_READY')

    res = row.result
    run_cfg = row.run_config if isinstance(row.run_config, dict) else {}
    res_cfg = res.get('config') or {}
    ds = res.get('dataset') or {}
    oos = res.get('oos') or {}
    bt = res.get('backtest') or {}
    bt_net = bt.get('net') or {}
    bt_exc = bt.get('excess') or {}
    recon = res.get('reconciliation') or {}
    windows = res.get('windows') or []

    win_ics = [
        float(w['oos']['rank_ic_mean'])
        for w in windows
        if isinstance(w.get('oos'), dict) and w['oos'].get('rank_ic_mean') is not None
    ]
    mid = len(win_ics) // 2
    early_ic = round(sum(win_ics[:mid]) / mid, 6) if mid > 0 else None
    late_ic = round(sum(win_ics[mid:]) / (len(win_ics) - mid), 6) if len(win_ics) > mid and mid > 0 else None

    feat_counts: dict[str, int] = {}
    for w in windows:
        for tf in (w.get('top_features') or [])[:3]:
            name = tf.get('feature')
            if name:
                feat_counts[name] = feat_counts.get(name, 0) + 1
    top_features = [k for k, _ in sorted(feat_counts.items(), key=lambda x: (-x[1], x[0]))[:6]]

    observed = dict(
        oos_rank_ic=oos.get('rank_ic_mean'),
        oos_rank_icir=oos.get('rank_icir'),
        ic_positive_ratio=oos.get('ic_positive_ratio'),
        total_return=bt.get('total_return'),
        benchmark_total_return=bt.get('benchmark_total_return'),
        net_annualized_return=bt_net.get('annualized_return'),
        excess_annualized_return=bt_exc.get('annualized_return'),
        excess_ir=bt_exc.get('information_ratio'),
        max_drawdown=bt_net.get('max_drawdown'),
        turnover_mean=bt.get('turnover_mean'),
        cost_total_ratio=bt.get('cost_total_ratio'),
        reconciliation_passed=bool(recon.get('passed')),
        equity_max_rel_diff=recon.get('equity_max_rel_diff'),
        lot_violations=int(recon.get('lot_violations') or 0),
        fills=int(recon.get('fills') or 0),
        windows_count=len(windows),
        early_rank_ic=early_ic,
        late_rank_ic=late_ic,
        top_features=top_features,
    )

    current_config = dict(
        start_date=str(run_cfg.get('start_date') or ds.get('start_date') or ''),
        end_date=str(run_cfg.get('end_date') or ds.get('end_date') or ''),
        universe_size=int(run_cfg.get('universe_size') or (ds.get('universe') or {}).get('size') or 1500),
        train_sessions=int(run_cfg.get('train_sessions') or res_cfg.get('train_sessions') or 250),
        valid_sessions=int(run_cfg.get('valid_sessions') or res_cfg.get('valid_sessions') or 60),
        test_sessions=int(run_cfg.get('test_sessions') or res_cfg.get('test_sessions') or 60),
        topk=int(run_cfg.get('topk') or res_cfg.get('topk') or 50),
        n_drop=int(run_cfg.get('n_drop') or res_cfg.get('n_drop') or 5),
        num_boost_round=int(run_cfg.get('num_boost_round') or (res_cfg.get('lgbm') or {}).get('num_boost_round') or 1000),
    )
    suggested = dict(current_config)
    diagnosis: list[dict] = []

    rank_ic = observed['oos_rank_ic']
    tot_ret = observed['total_return']
    bench_ret = observed['benchmark_total_return']
    mdd = observed['max_drawdown']
    turnover = observed['turnover_mean']
    cost_ratio = observed['cost_total_ratio']

    if not observed['reconciliation_passed']:
        diagnosis.append(dict(
            code='RECONCILIATION_FAILED',
            severity='high',
            summary='独立账本重放对账未通过，需先排查撮合价格、复权因子或 100 股整手规则，再评估策略收益。',
            evidence=f"passed=False, max_rel={observed['equity_max_rel_diff']}, lot_violations={observed['lot_violations']}",
        ))

    if (
        rank_ic is not None and float(rank_ic) >= 0.02
        and tot_ret is not None and bench_ret is not None and float(tot_ret) < float(bench_ret)
        and ((turnover is not None and float(turnover) >= 0.10) or (cost_ratio is not None and float(cost_ratio) >= 0.08))
    ):
        diagnosis.append(dict(
            code='COST_DRAG_ALPHA',
            severity='high',
            summary='样本外 Rank IC 显著为正但净收益跑输基准，高换手带来的双边交易成本吞噬了 Alpha；建议降低每日换出数 N-Drop 并适度扩大持仓 TopK。',
            evidence=f'rank_ic={rank_ic}, total_return={tot_ret}, benchmark={bench_ret}, turnover_mean={turnover}, cost_total_ratio={cost_ratio}',
        ))
        suggested['n_drop'] = max(1, min(suggested['n_drop'] - 2, max(1, suggested['topk'] // 25)))
        suggested['topk'] = min(150, suggested['topk'] + 20)

    if mdd is not None and abs(float(mdd)) > 0.25:
        diagnosis.append(dict(
            code='HIGH_DRAWDOWN',
            severity='high',
            summary='组合最大回撤超过 25%，建议增加持仓分散度（提高 TopK）以平滑单一风格回撤。',
            evidence=f'max_drawdown={mdd}, topk={current_config["topk"]}',
        ))
        suggested['topk'] = min(200, max(suggested['topk'], current_config['topk'] + 20))

    if early_ic is not None and late_ic is not None and early_ic > 0.02 and late_ic < early_ic * 0.7:
        diagnosis.append(dict(
            code='ALPHA_DECAY',
            severity='medium',
            summary='后半段滚动窗口的样本外 Rank IC 较前半段明显衰减，建议适度缩短训练窗口以加快适应风格切换。',
            evidence=f'early_rank_ic={early_ic}, late_rank_ic={late_ic}',
        ))
        suggested['train_sessions'] = max(120, suggested['train_sessions'] - 50)

    if rank_ic is not None and float(rank_ic) < 0.015:
        diagnosis.append(dict(
            code='WEAK_OOS_SIGNAL',
            severity='medium',
            summary='样本外 Rank IC 偏弱，建议调整流动性池规模或增加训练轮数以提升截面区分度。',
            evidence=f'rank_ic={rank_ic}, rank_icir={observed["oos_rank_icir"]}',
        ))
        suggested['num_boost_round'] = min(2000, suggested['num_boost_round'] + 200)

    if not diagnosis:
        diagnosis.append(dict(
            code='HEALTHY_LAKE_RUN',
            severity='info',
            summary='样本外信号与独立账本对账均表现健康，可尝试微调 TopK/N-Drop 做换手-超额前沿对比。',
            evidence=f'rank_ic={rank_ic}, rank_icir={observed["oos_rank_icir"]}, total_return={tot_ret}',
        ))
        suggested['n_drop'] = max(1, suggested['n_drop'] - 1)

    usage = None
    actual_amount = None
    if body.mode == 'live':
        sys_msg = (
            '你是量化多因子滚动研究诊断专家。严格基于提供的确定性 observed_metrics 分析全市场 Alpha158 滚动训练与 TopK 回测，'
            '不得编造或修改 observed_metrics。输出 JSON: {"suggested_config": {"universe_size": int, "train_sessions": int, '
            '"valid_sessions": int, "test_sessions": int, "topk": int, "n_drop": int, "num_boost_round": int}, "diagnosis_note": "..."}。'
        )
        raw, usage, actual_amount = _call_deepseek_json(
            sys_msg,
            dict(observed_metrics=observed, current_config=current_config, goal=body.goal),
            db=db, space=space, user=user, source='lake_research_diagnosis',
        )
        if isinstance(raw, dict):
            sc = raw.get('suggested_config')
            if isinstance(sc, dict):
                suggested['universe_size'] = _clamp_int(sc.get('universe_size'), 100, 3000, suggested['universe_size'])
                suggested['train_sessions'] = _clamp_int(sc.get('train_sessions'), 120, 750, suggested['train_sessions'])
                suggested['valid_sessions'] = _clamp_int(sc.get('valid_sessions'), 20, 250, suggested['valid_sessions'])
                suggested['test_sessions'] = _clamp_int(sc.get('test_sessions'), 20, 250, suggested['test_sessions'])
                suggested['topk'] = _clamp_int(sc.get('topk'), 10, 300, suggested['topk'])
                suggested['n_drop'] = _clamp_int(sc.get('n_drop'), 1, min(50, suggested['topk'] - 1), suggested['n_drop'])
                suggested['num_boost_round'] = _clamp_int(sc.get('num_boost_round'), 50, 3000, suggested['num_boost_round'])
            if raw.get('diagnosis_note'):
                diagnosis.append(dict(
                    code='LLM_INSIGHT',
                    severity='info',
                    summary=str(raw['diagnosis_note'])[:400],
                    evidence=f'model={MODEL}',
                ))

    if suggested['n_drop'] >= suggested['topk']:
        suggested['n_drop'] = max(1, suggested['topk'] - 1)

    return dict(
        mode=body.mode,
        task_id=str(task_id),
        observed_metrics=observed,
        diagnosis=diagnosis,
        suggested_config=suggested,
        auto_persisted=False,
        confirmation_required=True,
        usage=usage,
        actual_amount=actual_amount,
    )
