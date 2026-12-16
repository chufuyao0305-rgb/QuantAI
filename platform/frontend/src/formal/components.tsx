import type { ReactNode } from 'react'
import { Alert, Tag } from 'antd'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'

export type ConnectStatus = 'live' | 'partial' | 'none'

export function StatusTag({ status }: { status: ConnectStatus }) {
  const { t } = useTranslation('formal')
  const meta: Record<ConnectStatus, { label: string; color?: string }> = {
    live: { label: t('ui.badgeLive'), color: 'success' },
    partial: { label: t('ui.badgePartial'), color: 'gold' },
    none: { label: t('ui.badgeNone') },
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
  status?: ConnectStatus
  actions?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="formal-page">
      <div className="qa-page-head">
        <div style={{ minWidth: 0 }}>
          <h2 className="qa-page-title" data-testid="page-title">
            {title}
            <StatusTag status={status} />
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
  const { t } = useTranslation('formal')
  if (perm && !can(perm)) {
    return (
      <FormalPanel>
        <Alert
          type="warning"
          showIcon
          message={t('ui.deniedTitle')}
          description={t('ui.deniedDesc', { perm, role })}
        />
      </FormalPanel>
    )
  }
  return <>{children}</>
}

export function UnconnectedPage({
  title,
  desc,
  links,
}: {
  title: ReactNode
  desc?: ReactNode
  links?: { to: string; label: string }[]
}) {
  const { t } = useTranslation('formal')
  return (
    <FormalPage title={title} desc={desc} status="none">
      <FormalPanel>
        <Alert type="info" showIcon message={t('ui.unconnectedTitle')} description={t('ui.unconnectedDesc')} />
      </FormalPanel>
      {links && links.length > 0 ? (
        <FormalPanel>
          <div className="formal-related">
            <span className="qa-dim">{t('ui.related')}：</span>
            {links.map((l) => (
              <Link key={l.to} to={l.to} className="qa-link">
                {l.label}
              </Link>
            ))}
          </div>
        </FormalPanel>
      ) : null}
    </FormalPage>
  )
}
