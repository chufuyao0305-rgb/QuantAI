"""GAP-12: AI-assisted declarative strategy drafting and backtest diagnosis loop.

Safety guarantees:
- Only produces declarative `dsl_rules` parameters validated by `strategy_dsl.validate_params`
  (zero eval/exec, strict indicator/operator whitelist, finite numbers only).
- Drafts and optimization suggestions NEVER auto-persist; callers must explicitly confirm
  and submit via `POST /api/v1/strategies`.
- Backtest diagnosis always anchors on deterministic, unmodified `observed_metrics` from
  persisted backtest task results.
"""
import json
import os
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field
from sqlalchemy import text

import strategy_dsl
from live_model_budget import MODEL


class DraftRequest(BaseModel, extra='forbid'):
    prompt: str = Field(min_length=2, max_length=1000)
    name: str | None = Field(default=None, max_length=80)
    mode: Literal['offline', 'live'] = 'offline'


class DiagnoseRequest(BaseModel, extra='forbid'):
    mode: Literal['offline', 'live'] = 'offline'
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


def _offline_draft(prompt: str, name: str | None) -> dict:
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
        engine_mode='offline',
        prompt=prompt,
    )


def _call_deepseek_json(system_prompt: str, user_payload: dict) -> dict:
    token = os.environ.get('DEEPSEEK_API_KEY')
    if os.environ.get('QUANTAI_LIVE_MODELS_ENABLED') != '1' or not token:
        raise ValueError('DEEPSEEK_DISABLED')
    try:
        with httpx.Client(timeout=25, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                'https://api.deepseek.com/chat/completions',
                headers={'Authorization': f'Bearer {token}'},
                json=dict(
                    model=MODEL,
                    max_tokens=1024,
                    response_format={'type': 'json_object'},
                    thinking={'type': 'disabled'},
                    messages=[
                        {'role': 'system', 'content': system_prompt},
                        {'role': 'user', 'content': json.dumps(user_payload, ensure_ascii=False)},
                    ],
                ),
            )
            response.raise_for_status()
            content = response.json()['choices'][0]['message']['content']
            return json.loads(content)
    except httpx.HTTPStatusError as exc:
        code = {
            401: 'DEEPSEEK_KEY_REJECTED',
            402: 'DEEPSEEK_BALANCE_REQUIRED',
            429: 'DEEPSEEK_RATE_LIMITED',
        }.get(exc.response.status_code, 'DEEPSEEK_FAILED')
        raise ValueError(code) from None
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        raise ValueError('AI_DRAFT_INVALID') from None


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


def generate_draft(body: DraftRequest) -> dict:
    if body.mode == 'offline':
        return _offline_draft(body.prompt, body.name)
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
    raw = _call_deepseek_json(sys_msg, dict(prompt=body.prompt, preferred_name=body.name))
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
    )


def _base_dsl_from_strategy(strategy: dict) -> dict:
    kind = strategy.get('kind')
    params = strategy.get('params') or {}
    if kind == 'dsl_rules':
        return strategy_dsl.validate_params(params)
    if kind == 'valuation_value':
        field = params.get('field', 'pe_ttm')
        ind = field if field in ('pe_ttm', 'pb_mrq') else 'pe_ttm'
        return strategy_dsl.validate_params(dict(
            entry_logic='all',
            entry_rules=[dict(indicator=ind, op='gt', value=0.0)],
            exit_rules=[],
            rank_by=ind,
            rank_order='asc',
            top_n=int(params.get('top_n', 3)),
            hold_days=int(params.get('hold_days', 5)),
            stop_loss_pct=None,
            take_profit_pct=None,
            max_position_weight=0.5,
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
    strategy = res.get('strategy') or {}
    blocked = res.get('blocked_orders') or []

    observed = dict(
        return_rate=metrics.get('return_rate'),
        max_drawdown=std.get('max_drawdown'),
        sharpe_ratio=std.get('sharpe_ratio'),
        win_rate=std.get('win_rate'),
        orders=int(metrics.get('orders') or 0),
        sessions=int(metrics.get('sessions') or 0),
        blocked_orders=len(blocked),
        strategy_id=strategy.get('id'),
        strategy_name=strategy.get('name') or 'Strategy',
        strategy_kind=strategy.get('kind') or 'unknown',
    )

    base = _base_dsl_from_strategy(strategy)
    tuned = json.loads(json.dumps(base))
    diagnosis: list[dict] = []

    mdd = observed['max_drawdown']
    ret = observed['return_rate']
    orders = observed['orders']
    sessions = max(1, observed['sessions'])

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
        if mdd is not None and float(mdd) > 0.12:
            diagnosis.append(dict(
                code='HIGH_DRAWDOWN',
                severity='high',
                summary='最大回撤偏高，建议启用或收紧止损并降低单票集中度。',
                evidence=f'max_drawdown={mdd}',
            ))
            tuned['stop_loss_pct'] = min(tuned.get('stop_loss_pct') or 0.08, 0.08)
            tuned['max_position_weight'] = round(min(float(tuned.get('max_position_weight', 0.5)), 0.35), 2)
        if ret is not None and float(ret) < 0:
            diagnosis.append(dict(
                code='NEGATIVE_RETURN',
                severity='high',
                summary='区间收益为负，建议增加均线多头趋势过滤以回避下行阶段。',
                evidence=f'return_rate={ret}',
            ))
            if not any(r['indicator'] == 'ma_ratio_5_20' for r in tuned['entry_rules']) and len(tuned['entry_rules']) < 8:
                tuned['entry_rules'].append(dict(indicator='ma_ratio_5_20', op='gt', value=0.0))
            if tuned.get('stop_loss_pct') is None:
                tuned['stop_loss_pct'] = 0.08
        if orders > sessions * 0.6:
            diagnosis.append(dict(
                code='HIGH_TURNOVER',
                severity='medium',
                summary='交易频率偏高，手续费与滑点磨损明显，建议适当延长持有周期。',
                evidence=f'orders={orders}, sessions={sessions}',
            ))
            tuned['hold_days'] = min(60, int(tuned['hold_days']) + 5)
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
            summary='回测交易与回撤处于常规区间，建议补充止盈/止损保护做样本外稳健性对比。',
            evidence=f'return_rate={ret}, max_drawdown={mdd}, orders={orders}',
        ))
        if tuned.get('stop_loss_pct') is None:
            tuned['stop_loss_pct'] = 0.10
        if tuned.get('take_profit_pct') is None:
            tuned['take_profit_pct'] = 0.25

    if body.mode == 'live':
        sys_msg = (
            '你是量化回测诊断助手。严格基于提供的确定性 observed_metrics 给出优化后的 dsl_rules params，'
            '不得编造或修改 observed_metrics。输出 JSON: {"params": {...}, "diagnosis_note": "..."}。'
        )
        raw = _call_deepseek_json(sys_msg, dict(observed_metrics=observed, current_dsl=base, goal=body.goal))
        if isinstance(raw, dict) and isinstance(raw.get('params'), dict):
            tuned = raw['params']
        if isinstance(raw, dict) and raw.get('diagnosis_note'):
            diagnosis.append(dict(
                code='LLM_INSIGHT',
                severity='info',
                summary=str(raw['diagnosis_note'])[:300],
                evidence='live_model_assisted',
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
    )
