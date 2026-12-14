import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Alert, Button, Empty, Modal, Result, Spin, Tag, Tooltip, Typography } from 'antd'
import { InfoCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { ApiError, query } from '@/mock/api'
import { fmtUsd } from '@/utils/format'

const { Text } = Typography

export function DemoBadge({ label }: { label?: string }) {
  const { t } = useTranslation()
  return (
    <Tooltip title={t('common.demoNotice')}>
      <span className="qa-demo-badge" data-testid="demo-badge">
        ● {label ?? t('common.demo')}
      </span>
    </Tooltip>
  )
}

export function DemoStrip() {
  const { t } = useTranslation()
  return (
    <div className="qa-demo-strip" data-testid="demo-strip">
      <InfoCircleOutlined />
      <span>{t('common.demoNotice')}</span>
    </div>
  )
}

export function PageHeader({
  title,
  desc,
  actions,
  badge,
}: {
  title: ReactNode
  desc?: ReactNode
  actions?: ReactNode
  badge?: ReactNode
}) {
  return (
    <div className="qa-page-head">
      <div style={{ minWidth: 0 }}>
        <h2 className="qa-page-title" data-testid="page-title">
          {title}
          {badge}
          <DemoBadge />
        </h2>
        {desc ? <p className="qa-page-desc">{desc}</p> : null}
      </div>
      {actions ? <div className="qa-page-actions">{actions}</div> : null}
    </div>
  )
}

export function Panel({
  title,
  extra,
  children,
  flush,
  bodyStyle,
  dataTestId,
}: {
  title?: ReactNode
  extra?: ReactNode
  children: ReactNode
  flush?: boolean
  bodyStyle?: React.CSSProperties
  dataTestId?: string
}) {
  return (
    <section className="qa-panel" data-testid={dataTestId}>
      {title || extra ? (
        <header className="qa-panel-head">
          <div className="qa-panel-title">{title}</div>
          {extra ? <div className="qa-flex">{extra}</div> : null}
        </header>
      ) : null}
      <div className={`qa-panel-body${flush ? ' flush' : ''}`} style={bodyStyle}>
        {children}
      </div>
    </section>
  )
}

export function KpiCard({
  label,
  value,
  foot,
  tone,
  testId,
}: {
  label: ReactNode
  value: ReactNode
  foot?: ReactNode
  tone?: 'up' | 'down' | 'flat'
  testId?: string
}) {
  return (
    <div className="qa-kpi" data-testid={testId}>
      <div className="qa-kpi-label">{label}</div>
      <div className={`qa-kpi-value ${tone ?? ''}`}>{value}</div>
      {foot ? <div className="qa-kpi-foot">{foot}</div> : null}
    </div>
  )
}

type Tone = 'success' | 'warn' | 'danger' | 'info' | 'neutral' | 'accent'

const STATUS_TONE: Record<string, Tone> = {
  queued: 'neutral',
  running: 'info',
  cancelling: 'warn',
  succeeded: 'success',
  failed: 'danger',
  cancelled: 'neutral',
  partial: 'warn',
  submitted: 'info',
  filled: 'success',
  partially_filled: 'warn',
  rejected: 'danger',
  draft: 'neutral',
  published: 'success',
  active: 'success',
  archived: 'neutral',
  enabled: 'success',
  disabled: 'neutral',
  connected: 'success',
  degraded: 'warn',
  ready: 'success',
  ok: 'success',
  down: 'danger',
  pass: 'success',
  warn: 'warn',
  fail: 'danger',
  positive: 'success',
  negative: 'danger',
  neutral_label: 'neutral',
  unevaluated: 'neutral',
  strict: 'info',
  exploratory: 'warn',
  listed: 'success',
  suspended: 'warn',
  st: 'danger',
  delisted: 'neutral',
  invited: 'warn',
  denied: 'danger',
  success: 'success',
  low: 'success',
  mid: 'warn',
  high: 'danger',
}

export function StatusTag({ status, text, testId }: { status: string; text: string; testId?: string }) {
  const tone = STATUS_TONE[status] ?? 'neutral'
  return (
    <span className={`qa-pill qa-pill-${tone}`} data-testid={testId ?? `status-${status}`} data-status={status}>
      {text}
    </span>
  )
}

export function FieldGrid({ items }: { items: { label: ReactNode; value: ReactNode }[] }) {
  return (
    <div className="qa-field-grid">
      {items.map((item, i) => (
        <div className="qa-field" key={i}>
          <div className="qa-field-label">{item.label}</div>
          <div className="qa-field-value">{item.value}</div>
        </div>
      ))}
    </div>
  )
}

export interface AsyncState<T> {
  loading: boolean
  data?: T
  error?: ApiError
  reload: () => void
}

export function useAsync<T>(fn: (signal: AbortSignal) => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [state, setState] = useState<{ loading: boolean; data?: T; error?: ApiError }>({ loading: true })
  const [nonce, setNonce] = useState(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(fn, deps)
  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()
    setState((prev) => ({ ...prev, loading: true, error: undefined }))
    run(controller.signal)
      .then((data) => {
        if (!cancelled) setState({ loading: false, data })
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setState({ loading: false, error: error instanceof ApiError ? error : new ApiError('UNKNOWN', 'error.generic') })
        }
      })
    return () => {
      cancelled = true
      controller.abort()
    }
  }, [run, nonce])
  return { ...state, reload: () => setNonce((n) => n + 1) }
}

export function AsyncBoundary<T>({
  state,
  children,
  empty,
  emptyText,
  minHeight = 160,
}: {
  state: AsyncState<T>
  children: (data: T) => ReactNode
  empty?: (data: T) => boolean
  emptyText?: string
  minHeight?: number
}) {
  const { t } = useTranslation()
  if (state.loading) {
    return (
      <div style={{ minHeight, display: 'grid', placeItems: 'center' }} data-testid="state-loading">
        <Spin tip={t('common.loading')} />
      </div>
    )
  }
  if (state.error) {
    return (
      <div style={{ minHeight }} data-testid="state-error">
        <Result
          status="error"
          title={t('common.error')}
          subTitle={
            <span>
              {state.error.messageKey.startsWith('error.') ? t(state.error.messageKey as never) : state.error.messageKey}
              <br />
              <Text type="secondary" style={{ fontSize: 11 }}>
                {t('error.requestId')}: {state.error.requestId} · code {state.error.code}
              </Text>
            </span>
          }
          extra={
            <Button type="primary" icon={<ReloadOutlined />} onClick={state.reload} data-testid="button-retry">
              {t('common.retry')}
            </Button>
          }
        />
      </div>
    )
  }
  const data = state.data as T
  if (data === undefined) return <div style={{ minHeight }} />
  if (empty?.(data)) {
    return (
      <div style={{ minHeight, display: 'grid', placeItems: 'center' }} data-testid="state-empty">
        <Empty description={emptyText ?? t('common.empty')} image={Empty.PRESENTED_IMAGE_SIMPLE} />
      </div>
    )
  }
  return <>{children(data)}</>
}

/** 页面级加载门：模拟一次读请求，用于统一 loading/error/retry；业务数据仍从 store 实时读取 */
export function usePageLoad(deps: unknown[] = []): AsyncState<true> {
  return useAsync((signal) => query(() => true as const, signal), deps)
}

export function usePermission() {
  const currentUserId = useAppStore((s) => s.currentUserId)
  const members = useAppStore((s) => s.db.members)
  const roles = useAppStore((s) => s.db.roles)
  const member = members.find((m) => m.id === currentUserId)
  const role = roles.find((r) => r.id === member?.roleId)
  return { member, role, readOnly: Boolean(role?.readOnly), canRun: Boolean(role && !role.readOnly) }
}

export function ReadOnlyAlert() {
  const { t } = useTranslation()
  const { readOnly } = usePermission()
  if (!readOnly) return null
  return (
    <Alert
      type="warning"
      showIcon
      style={{ marginBottom: 10 }}
      message={t('common.readOnlyTitle')}
      description={t('common.readOnlyHint')}
      data-testid="alert-readonly"
    />
  )
}

export interface RunConfirmProps {
  open: boolean
  title: string
  summary: ReactNode
  warnings?: ReactNode
  estimateUsd?: number
  onCancel: () => void
  onConfirm: () => void
  confirmText?: string
  loading?: boolean
}

export function RunConfirmModal({
  open,
  title,
  summary,
  warnings,
  estimateUsd,
  onCancel,
  onConfirm,
  confirmText,
  loading,
}: RunConfirmProps) {
  const { t } = useTranslation()
  return (
    <Modal
      open={open}
      title={title}
      onCancel={onCancel}
      onOk={onConfirm}
      okText={confirmText ?? t('common.confirmRun')}
      cancelText={t('common.cancel')}
      confirmLoading={loading}
      okButtonProps={{ 'data-testid': 'button-confirm-run' } as never}
      destroyOnClose
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div>{summary}</div>
        {estimateUsd !== undefined ? (
          <div className="qa-small qa-muted">
            {t('common.budgetEstimate')}: <span className="qa-mono">{fmtUsd(estimateUsd)}</span> · {t('common.estimateOnly')}
          </div>
        ) : null}
        {warnings ? <Alert type="warning" showIcon message={warnings} /> : null}
      </div>
    </Modal>
  )
}

export function CostBar({ used, reserved, limit }: { used: number; reserved: number; limit: number }) {
  const { t } = useTranslation()
  const pct = limit > 0 ? Math.min(100, ((used + reserved) / limit) * 100) : 0
  return (
    <div>
      <div className="qa-flex-between qa-small" style={{ marginBottom: 4 }}>
        <span className="qa-muted">
          {t('common.budgetUsed')} {fmtUsd(used)} · {t('common.budgetReserved')} {fmtUsd(reserved)}
        </span>
        <span className="qa-dim">
          {t('common.budget')} {fmtUsd(limit)}
        </span>
      </div>
      <div className="qa-bar">
        <div className="qa-bar-used" style={{ width: `${Math.min(100, (used / Math.max(limit, 1)) * 100)}%` }} />
        <div
          className="qa-bar-reserved"
          style={{ width: `${Math.max(0, Math.min(100 - (used / Math.max(limit, 1)) * 100, (reserved / Math.max(limit, 1)) * 100))}%` }}
        />
      </div>
      <div className="qa-dim qa-small" style={{ marginTop: 3 }}>
        {pct.toFixed(1)}%
      </div>
    </div>
  )
}

export function Mono({ children }: { children: ReactNode }) {
  return <span className="qa-mono">{children}</span>
}

export function StatusLegend() {
  const { t } = useTranslation()
  const items = useMemo(
    () => [
      { status: 'succeeded', text: t('taskStatus.succeeded') },
      { status: 'running', text: t('taskStatus.running') },
      { status: 'queued', text: t('taskStatus.queued') },
      { status: 'failed', text: t('taskStatus.failed') },
      { status: 'cancelled', text: t('taskStatus.cancelled') },
    ],
    [t],
  )
  return (
    <div className="qa-flex" style={{ flexWrap: 'wrap', gap: 6 }}>
      {items.map((i) => (
        <StatusTag key={i.status} status={i.status} text={i.text} />
      ))}
    </div>
  )
}

export function TagList({ items, tone = 'neutral' }: { items: string[]; tone?: string }) {
  return (
    <div className="qa-flex" style={{ flexWrap: 'wrap', gap: 4 }}>
      {items.map((i) => (
        <Tag key={i} className={`qa-mini-tag qa-mini-${tone}`} bordered={false}>
          {i}
        </Tag>
      ))}
    </div>
  )
}
