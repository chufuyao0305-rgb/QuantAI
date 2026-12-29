import { Button, Input, Select, Space, Switch } from 'antd'

export type DslRule = { indicator: string; op: string; value: number }

export type DslDraft = {
  entry_logic: 'all' | 'any'
  entry_rules: DslRule[]
  exit_rules: DslRule[]
  rank_by: string
  rank_order: 'desc' | 'asc'
  top_n: number
  hold_days: number
  stop_loss_pct: number | null
  take_profit_pct: number | null
  max_position_weight: number
  regime_timing: boolean
}

const INDICATORS = [
  'return_1', 'return_5', 'return_20', 'ma_ratio_5_20', 'rsi_14', 'volatility_5', 'volume_ratio_5',
  'pe_ttm', 'pb_mrq', 'roe', 'net_profit_yoy', 'debt_to_assets', 'cfo_to_np',
]
const RANKS = ['return_5', 'return_20', 'ma_ratio_5_20', 'rsi_14', 'pe_ttm', 'pb_mrq', 'roe', 'net_profit_yoy', 'debt_to_assets', 'cfo_to_np']
const OPS = ['gt', 'gte', 'lt', 'lte']

export const DEFAULT_DSL: DslDraft = {
  entry_logic: 'all',
  entry_rules: [{ indicator: 'return_5', op: 'gt', value: 0 }],
  exit_rules: [],
  rank_by: 'return_5',
  rank_order: 'desc',
  top_n: 3,
  hold_days: 5,
  stop_loss_pct: null,
  take_profit_pct: null,
  max_position_weight: 0.5,
  regime_timing: false,
}

export function dslFromParams(params: Record<string, unknown> | undefined): DslDraft {
  const src = params ?? {}
  const rules = Array.isArray(src.entry_rules) ? src.entry_rules as DslRule[] : DEFAULT_DSL.entry_rules
  const exits = Array.isArray(src.exit_rules) ? src.exit_rules as DslRule[] : []
  return {
    ...DEFAULT_DSL,
    entry_logic: src.entry_logic === 'any' ? 'any' : 'all',
    entry_rules: rules.length ? rules : DEFAULT_DSL.entry_rules,
    exit_rules: exits,
    rank_by: typeof src.rank_by === 'string' ? src.rank_by : DEFAULT_DSL.rank_by,
    rank_order: src.rank_order === 'asc' ? 'asc' : 'desc',
    top_n: Number(src.top_n) || DEFAULT_DSL.top_n,
    hold_days: Number(src.hold_days) || DEFAULT_DSL.hold_days,
    stop_loss_pct: src.stop_loss_pct == null || src.stop_loss_pct === '' ? null : Number(src.stop_loss_pct),
    take_profit_pct: src.take_profit_pct == null || src.take_profit_pct === '' ? null : Number(src.take_profit_pct),
    max_position_weight: Number(src.max_position_weight) || DEFAULT_DSL.max_position_weight,
    regime_timing: Boolean(src.regime_timing),
  }
}

export function dslToParams(draft: DslDraft): Record<string, unknown> {
  return {
    entry_logic: draft.entry_logic,
    entry_rules: draft.entry_rules,
    exit_rules: draft.exit_rules,
    rank_by: draft.rank_by,
    rank_order: draft.rank_order,
    top_n: draft.top_n,
    hold_days: draft.hold_days,
    stop_loss_pct: draft.stop_loss_pct,
    take_profit_pct: draft.take_profit_pct,
    max_position_weight: draft.max_position_weight,
    regime_timing: draft.regime_timing,
  }
}

function RuleRows({
  rules,
  onChange,
  disabled,
}: {
  rules: DslRule[]
  onChange: (rules: DslRule[]) => void
  disabled?: boolean
}) {
  return (
    <Space direction="vertical" style={{ width: '100%' }} size={8}>
      {rules.map((rule, idx) => (
        <Space key={idx} wrap>
          <Select
            disabled={disabled}
            style={{ width: 170 }}
            value={rule.indicator}
            onChange={(indicator) => onChange(rules.map((item, i) => (i === idx ? { ...item, indicator } : item)))}
            options={INDICATORS.map((value) => ({ value, label: value }))}
          />
          <Select
            disabled={disabled}
            style={{ width: 90 }}
            value={rule.op}
            onChange={(op) => onChange(rules.map((item, i) => (i === idx ? { ...item, op } : item)))}
            options={OPS.map((value) => ({ value, label: value }))}
          />
          <Input
            disabled={disabled}
            type="number"
            style={{ width: 110 }}
            value={rule.value}
            onChange={(e) => onChange(rules.map((item, i) => (i === idx ? { ...item, value: Number(e.target.value) } : item)))}
          />
          <Button disabled={disabled || rules.length <= 1} onClick={() => onChange(rules.filter((_, i) => i !== idx))}>
            删除
          </Button>
        </Space>
      ))}
      <Button disabled={disabled || rules.length >= 8} onClick={() => onChange([...rules, { indicator: 'return_5', op: 'gt', value: 0 }])}>
        添加条件
      </Button>
    </Space>
  )
}

export function DslEditor({
  value,
  onChange,
  disabled,
}: {
  value: DslDraft
  onChange: (next: DslDraft) => void
  disabled?: boolean
}) {
  return (
    <Space direction="vertical" style={{ width: '100%' }} size={12}>
      <Space wrap>
        <Select
          disabled={disabled}
          style={{ width: 140 }}
          value={value.entry_logic}
          onChange={(entry_logic) => onChange({ ...value, entry_logic })}
          options={[{ value: 'all', label: '全部满足' }, { value: 'any', label: '任一满足' }]}
        />
        <Select
          disabled={disabled}
          style={{ width: 170 }}
          value={value.rank_by}
          onChange={(rank_by) => onChange({ ...value, rank_by })}
          options={RANKS.map((item) => ({ value: item, label: item }))}
        />
        <Select
          disabled={disabled}
          style={{ width: 110 }}
          value={value.rank_order}
          onChange={(rank_order) => onChange({ ...value, rank_order })}
          options={[{ value: 'desc', label: '降序' }, { value: 'asc', label: '升序' }]}
        />
        <Input disabled={disabled} type="number" min={1} max={20} style={{ width: 100 }} value={value.top_n} onChange={(e) => onChange({ ...value, top_n: Number(e.target.value) || 1 })} addonBefore="Top" />
        <Input disabled={disabled} type="number" min={1} max={60} style={{ width: 120 }} value={value.hold_days} onChange={(e) => onChange({ ...value, hold_days: Number(e.target.value) || 1 })} addonBefore="持有" />
      </Space>
      <div className="qa-small">入场条件</div>
      <RuleRows rules={value.entry_rules} disabled={disabled} onChange={(entry_rules) => onChange({ ...value, entry_rules })} />
      <div className="qa-small">离场条件（可选）</div>
      <Space direction="vertical" style={{ width: '100%' }}>
        {value.exit_rules.map((rule, idx) => (
          <Space key={idx} wrap>
            <Select disabled={disabled} style={{ width: 170 }} value={rule.indicator} onChange={(indicator) => onChange({ ...value, exit_rules: value.exit_rules.map((item, i) => (i === idx ? { ...item, indicator } : item)) })} options={INDICATORS.map((item) => ({ value: item, label: item }))} />
            <Select disabled={disabled} style={{ width: 90 }} value={rule.op} onChange={(op) => onChange({ ...value, exit_rules: value.exit_rules.map((item, i) => (i === idx ? { ...item, op } : item)) })} options={OPS.map((item) => ({ value: item, label: item }))} />
            <Input disabled={disabled} type="number" style={{ width: 110 }} value={rule.value} onChange={(e) => onChange({ ...value, exit_rules: value.exit_rules.map((item, i) => (i === idx ? { ...item, value: Number(e.target.value) } : item)) })} />
            <Button disabled={disabled} onClick={() => onChange({ ...value, exit_rules: value.exit_rules.filter((_, i) => i !== idx) })}>删除</Button>
          </Space>
        ))}
        <Button disabled={disabled || value.exit_rules.length >= 8} onClick={() => onChange({ ...value, exit_rules: [...value.exit_rules, { indicator: 'return_5', op: 'lt', value: 0 }] })}>
          添加离场条件
        </Button>
      </Space>
      <Space wrap>
        <Input disabled={disabled} type="number" step={0.01} min={0.01} max={0.5} style={{ width: 160 }} placeholder="止损比例" value={value.stop_loss_pct ?? ''} onChange={(e) => onChange({ ...value, stop_loss_pct: e.target.value === '' ? null : Number(e.target.value) })} />
        <Input disabled={disabled} type="number" step={0.01} min={0.02} max={2} style={{ width: 160 }} placeholder="止盈比例" value={value.take_profit_pct ?? ''} onChange={(e) => onChange({ ...value, take_profit_pct: e.target.value === '' ? null : Number(e.target.value) })} />
        <Input disabled={disabled} type="number" step={0.05} min={0.05} max={1} style={{ width: 180 }} value={value.max_position_weight} onChange={(e) => onChange({ ...value, max_position_weight: Number(e.target.value) || 0.5 })} addonBefore="单票上限" />
        <Space>
          <Switch disabled={disabled} checked={value.regime_timing} onChange={(regime_timing) => onChange({ ...value, regime_timing })} />
          <span className="qa-small">慢变量择时</span>
        </Space>
      </Space>
    </Space>
  )
}
