import { Button, Col, Input, Progress, Row, Select, Space, Tag, Tooltip } from 'antd'
import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import i18n from '../../i18n'

export type FeatureSet = 'basic_4' | 'alpha36' | 'alpha158'
export type ModelType = 'lightgbm' | 'ridge' | 'mlp'
export type CustomExprRow = { id: string; name: string; expr: string }

export type OosMetrics = { ic_mean: number | null; rank_ic_mean: number | null; icir: number | null; days: number }
export type FeatureImportanceItem = { feature: string; importance: number }

export function TrainingAdvancedConfig({
  featureSet,
  onFeatureSet,
  modelType,
  onModelType,
  customExprs,
  onCustomExprs,
  disabled,
}: {
  featureSet: FeatureSet
  onFeatureSet: (v: FeatureSet) => void
  modelType: ModelType
  onModelType: (v: ModelType) => void
  customExprs: CustomExprRow[]
  onCustomExprs: (rows: CustomExprRow[]) => void
  disabled: boolean
}) {
  const zh = i18n.language !== 'en'

  function addExpr() {
    onCustomExprs([
      ...customExprs,
      {
        id: crypto.randomUUID(),
        name: `mom_vol_${customExprs.length + 1}`,
        expr: '(close / Ref(close, 5) - 1) * Log(volume + 1)',
      },
    ])
  }

  return (
    <div style={{ marginTop: 10, padding: 12, borderRadius: 8, border: '1px solid var(--qa-border, #e5e7eb)' }}>
      <Row gutter={[12, 10]} align="middle">
        <Col xs={24} md={8}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '因子特征集 (Feature Set)' : 'Feature Set'}</div>
          <Select
            style={{ width: '100%' }}
            value={featureSet}
            onChange={(v) => onFeatureSet(v)}
            disabled={disabled}
            options={[
              { value: 'basic_4', label: zh ? 'basic_4 · 基础 4 特征（兼容）' : 'basic_4 · Basic 4 Features' },
              { value: 'alpha36', label: zh ? 'alpha36 · 中短周期量价因子集' : 'alpha36 · Short/Mid Alpha Set' },
              { value: 'alpha158', label: zh ? 'alpha158 · Qlib Alpha158 全因子集' : 'alpha158 · Qlib Alpha158 Factor Set' },
            ]}
          />
        </Col>
        <Col xs={24} md={8}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '模型族 (Model Family)' : 'Model Family'}</div>
          <Select
            style={{ width: '100%' }}
            value={modelType}
            onChange={(v) => onModelType(v)}
            disabled={disabled}
            options={[
              { value: 'lightgbm', label: 'LightGBM (Qlib LGBModel)' },
              { value: 'ridge', label: zh ? 'Ridge · 线性岭回归' : 'Ridge Regression' },
              { value: 'mlp', label: zh ? 'MLP · 多层感知机神经网络' : 'MLP Neural Regressor' },
            ]}
          />
        </Col>
        <Col xs={24} md={8} style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'flex-end', paddingTop: 18 }}>
          <Tooltip title={zh ? '安全 AST 白名单算子：Ref/Mean/Std/Max/Min/Delta/Abs/Log/Rank，禁止负 lag 与代码执行' : 'Safe AST whitelist: Ref/Mean/Std/Max/Min/Delta/Abs/Log/Rank (no eval/exec)'}>
            <Button size="small" icon={<PlusOutlined />} onClick={addExpr} disabled={disabled || customExprs.length >= 6}>
              {zh ? '添加自定义安全因子表达式' : 'Add Custom AST Factor'}
            </Button>
          </Tooltip>
        </Col>
      </Row>

      {customExprs.length > 0 && (
        <Space direction="vertical" style={{ width: '100%', marginTop: 10 }} size={6}>
          {customExprs.map((row) => (
            <div key={row.id} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Input
                style={{ width: 170 }}
                addonBefore={zh ? '名称' : 'Name'}
                value={row.name}
                disabled={disabled}
                onChange={(e) => onCustomExprs(customExprs.map((r) => (r.id === row.id ? { ...r, name: e.target.value } : r)))}
              />
              <Input
                style={{ flex: 1, minWidth: 260 }}
                addonBefore={zh ? '表达式' : 'Expr'}
                value={row.expr}
                disabled={disabled}
                onChange={(e) => onCustomExprs(customExprs.map((r) => (r.id === row.id ? { ...r, expr: e.target.value } : r)))}
              />
              <Button
                size="small"
                danger
                type="text"
                icon={<DeleteOutlined />}
                disabled={disabled}
                onClick={() => onCustomExprs(customExprs.filter((r) => r.id !== row.id))}
              />
            </div>
          ))}
        </Space>
      )}
    </div>
  )
}

export function TrainingInsightsBlock({
  oosMetrics,
  importance,
}: {
  oosMetrics?: OosMetrics | null
  importance?: FeatureImportanceItem[] | null
}) {
  const zh = i18n.language !== 'en'
  if (!oosMetrics && (!importance || importance.length === 0)) return null
  const top = (importance ?? []).slice(0, 10)
  const maxImp = Math.max(...top.map((x) => x.importance), 1e-9)

  return (
    <div style={{ marginTop: 12 }}>
      {oosMetrics && (
        <Space wrap style={{ marginBottom: 10 }}>
          <Tag color="blue">OOS IC: {oosMetrics.ic_mean !== null ? oosMetrics.ic_mean.toFixed(4) : '—'}</Tag>
          <Tag color="purple">Rank IC: {oosMetrics.rank_ic_mean !== null ? oosMetrics.rank_ic_mean.toFixed(4) : '—'}</Tag>
          <Tag color="geekblue">ICIR: {oosMetrics.icir !== null ? oosMetrics.icir.toFixed(4) : '—'}</Tag>
          <Tag>{zh ? `有效评估日: ${oosMetrics.days}` : `Eval Days: ${oosMetrics.days}`}</Tag>
        </Space>
      )}
      {top.length > 0 && (
        <div style={{ padding: 12, borderRadius: 8, border: '1px solid var(--qa-border, #e5e7eb)' }}>
          <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>
            {zh ? 'Top 10 特征重要性 (Feature Importance)' : 'Top 10 Feature Importance'}
          </div>
          <Space direction="vertical" style={{ width: '100%' }} size={4}>
            {top.map((item) => (
              <div key={item.feature} style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <span className="qa-mono qa-small" style={{ width: 150, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {item.feature}
                </span>
                <div style={{ flex: 1 }}>
                  <Progress
                    percent={Math.min(100, Math.round((item.importance / maxImp) * 100))}
                    size="small"
                    format={() => item.importance.toFixed(3)}
                  />
                </div>
              </div>
            ))}
          </Space>
        </div>
      )}
    </div>
  )
}
