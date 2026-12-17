import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Button, Spin } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'

/** 真实后端读取：统一处理 401 过期、错误码与手动刷新。可选传入 perm，无权限时不发请求以避免 403。 */
export function useLoad<T>(path: string | null | undefined, perm?: string) {
  const { api, can, onExpired } = useFormal()
  const effectivePath = !perm || can(perm) ? path : null
  const [data, setData] = useState<T>()
  const [error, setError] = useState('')
  // path 为空表示尚无可查询的前置条件（如未选账户或无权限）：不得停留在加载态。
  const [loading, setLoading] = useState(() => Boolean(effectivePath))
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!effectivePath) {
      setLoading(false)
      return
    }
    let stale = false
    setLoading(true)
    setError('')
    api<T>(effectivePath)
      .then((value) => {
        if (stale) return
        setData(value)
        setLoading(false)
      })
      .catch((reason) => {
        if (stale) return
        if (reason === 'expired') {
          onExpired()
          return
        }
        setError(typeof reason === 'string' ? reason : 'unavailable')
        setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, effectivePath, revision])
  return {
    data,
    error,
    loading,
    reload: () => setRevision((n) => n + 1),
    clear: () => setData(undefined),
    setData,
  }
}

/** 原型风格 KPI 卡片。 */
export function KpiCard({ label, value, foot, testId }: { label: ReactNode; value: ReactNode; foot?: ReactNode; testId?: string }) {
  return (
    <div className="qa-kpi" data-testid={testId}>
      <div className="qa-kpi-label">{label}</div>
      <div className="qa-kpi-value">{value}</div>
      {foot ? <div className="qa-kpi-foot">{foot}</div> : null}
    </div>
  )
}

export function KpiRow({ children }: { children: ReactNode }) {
  return <div className="qa-kpi-row">{children}</div>
}

/** 带标题栏的面板（对齐原型的 Panel 头部结构）。 */
export function Panel({
  title,
  extra,
  children,
  flush,
  testId,
}: {
  title?: ReactNode
  extra?: ReactNode
  children: ReactNode
  flush?: boolean
  testId?: string
}) {
  return (
    <section className="qa-panel" data-testid={testId}>
      {title || extra ? (
        <header className="qa-panel-head">
          <div className="qa-panel-title">{title}</div>
          {extra ? <div className="formal-panel-extra">{extra}</div> : null}
        </header>
      ) : null}
      <div className={flush ? 'qa-panel-body flush' : 'qa-panel-body'}>{children}</div>
    </section>
  )
}

/** 只读查询的加载/错误/重试包装。 */
export function Loadable({
  loading,
  error,
  reload,
  children,
}: {
  loading: boolean
  error: string
  reload: () => void
  children: ReactNode
}) {
  const { t } = useTranslation()
  const { t: tf } = useTranslation('formal')
  if (error) {
    const label =
      error === 'missing'
        ? tf('ui.recordMissing')
        : t(error) !== error
          ? t(error)
          : tf('ui.loadFailedChain').replace('{{code}}', error)
    return (
      <Alert
        type="error"
        showIcon
        message={label}
        action={
          <Button size="small" onClick={reload}>
            {t('retry')}
          </Button>
        }
      />
    )
  }
  if (loading) {
    return (
      <div className="formal-loading">
        <Spin />
      </div>
    )
  }
  return <>{children}</>
}

/** 错误码到当前语言文案：优先 identity 词条，否则给出通用提示。 */
export function describeCode(code: string, tf: (key: string) => string): string {
  return code ? tf('ui.loadFailedChain').replace('{{code}}', code) : tf('ui.loadFailed')
}
