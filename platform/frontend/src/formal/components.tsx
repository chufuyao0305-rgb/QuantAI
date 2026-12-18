import type { ReactNode } from 'react'
import { Alert, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'

export type ConnectStatus = 'live' | 'partial' | 'synthetic'

export function StatusTag({ status }: { status: ConnectStatus }) {
  const { t } = useTranslation('formal')
  const meta: Record<ConnectStatus, { label: string; color?: string }> = {
    live: { label: t('ui.badgeLive'), color: 'success' },
    partial: { label: t('ui.badgePartial'), color: 'gold' },
    synthetic: { label: t('ui.badgeSynthetic'), color: 'orange' },
  }
  return (
    <Tag color={meta[status].color} style={{ fontWeight: 500, marginInlineStart: 4 }} data-testid="connect-status">
      {meta[status].label}
    </Tag>
  )
}

export function FormalPage({
  title,
  desc,
  status = 'live',
  actions,
  children,
}: {
  title: ReactNode
  desc?: ReactNode
  /** 传 null 时不展示接入状态徽标（如 404 页面）。 */
  status?: ConnectStatus | null
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="formal-page">
      <div className="qa-page-head">
        <div style={{ minWidth: 0 }}>
          <h2 className="qa-page-title" data-testid="page-title">
            {title}
            {status ? <StatusTag status={status} /> : null}
          </h2>
          {desc ? <p className="qa-page-desc">{desc}</p> : null}
        </div>
        {actions ? <div className="qa-page-actions">{actions}</div> : null}
      </div>
      {children ? <div className="formal-stack">{children}</div> : null}
    </div>
  )
}

export function FormalPanel({ children, flush }: { children: ReactNode; flush?: boolean }) {
  return (
    <section className="qa-panel formal-panel">
      <div className={flush ? 'qa-panel-body flush' : 'qa-panel-body'}>{children}</div>
    </section>
  )
}

/** 按权限展示真实业务区块；无权限时给出明确说明，而不是隐藏后留白。 */
export function Guard({ perm, children }: { perm?: string; children: ReactNode }) {
  const { can, role } = useFormal()
  const { t, i18n } = useTranslation('formal')
  const allowed = !perm || can(perm) || (perm === 'market.read' && can('snapshots.manage'))
  if (perm && !allowed) {
    const permKey = `perm.${perm}`
    const permLabel = i18n.exists(permKey, { ns: 'formal' }) ? t(permKey) : perm
    return (
      <FormalPanel>
        <Alert
          type="warning"
          showIcon
          message={t('ui.deniedTitle')}
          description={t('ui.deniedDesc', { perm: permLabel, role })}
        />
      </FormalPanel>
    )
  }
  return <>{children}</>
}
