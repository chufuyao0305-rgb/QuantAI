import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Input, Space, Switch, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import { ACTIVE, fmtCnTime, fmtTimeText, useAutoReload } from '../shared'
import type { CollectionStatus } from './news-shared'
import { newsError, STREAM_DEFAULTS, useSourceName } from './news-shared'

const ONE_CLICK = ['cls', 'wallstreetcn', 'watchlist_cninfo'] as const
const PER_STOCK = ['cninfo', 'eastmoney'] as const
const CODE = /^\d{6}\.(SH|SZ)$/

export function NewsCollectionPanel({ onCollected }: { onCollected: () => void }) {
  const { t } = useTranslation('formal')
  const { t: tn } = useTranslation('translation')
  const { api, onExpired } = useFormal()
  const sourceName = useSourceName()
  const status = useLoad<CollectionStatus>('news/collection', 'news.manage')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState('')
  const [message, setMessage] = useState<{ type: 'success' | 'error' | 'info'; text: string } | null>(null)
  const pending = (status.data?.imports ?? []).some((i) => ACTIVE.includes(i.status))
  useAutoReload(status.reload, pending, 3000)

  const wasPending = useRef(false)
  useEffect(() => {
    if (wasPending.current && !pending) onCollected()
    wasPending.current = pending
  }, [pending, onCollected])

  async function collect(source: string, withCode?: string) {
    setBusy(source)
    setMessage(null)
    try {
      const body: Record<string, unknown> = { source, limit: source === 'watchlist_cninfo' ? 30 : withCode ? 30 : 50 }
      if (withCode) body.code = withCode
      await api('news-imports', body, crypto.randomUUID())
      setMessage({ type: 'info', text: t('news.importQueued') })
      status.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setMessage({ type: 'error', text: t('news.importFailed', { code: String(reason) }) })
    } finally {
      setBusy('')
    }
  }

  async function toggleStream(enabled: boolean) {
    setBusy('stream')
    setMessage(null)
    try {
      const params = { ...STREAM_DEFAULTS, ...(status.data?.schedule?.params ?? {}) }
      await api('task-schedules/by-kind/news_stream', { enabled, params }, undefined, 'PUT')
      status.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setMessage({ type: 'error', text: newsError(t, reason) })
    } finally {
      setBusy('')
    }
  }

  const schedule = status.data?.schedule
  const streamParams = { ...STREAM_DEFAULTS, ...(schedule?.params ?? {}) }
  const latestImport = (source: string) => status.data?.imports.find((i) => i.source === source)
  const importText = (source: string) => {
    const last = latestImport(source)
    if (!last) return '—'
    if (ACTIVE.includes(last.status)) return <Tag color="processing">{tn(last.status, { defaultValue: last.status })}</Tag>
    if (last.status !== 'succeeded') return <Tag color="error">{last.error_code ?? last.status}</Tag>
    const r = last.result ?? {}
    return (
      <span className="qa-small" title={fmtTimeText(last.created_at)}>
        {t('news.importResult', { fetched: r.fetched ?? 0, added: r.added_items ?? 0, merged: r.merged_sources ?? 0 })}
      </span>
    )
  }

  const rows = ['cls', 'wallstreetcn', 'cninfo', 'eastmoney'].map((source) => {
    const stat = status.data?.sources.find((s) => s.source_id === source)
    return { source, total: stat?.total ?? 0, last_24h: stat?.last_24h ?? 0, latest_at: stat?.latest_at ?? null }
  })

  return (
    <Panel
      title={t('news.collection')}
      testId="news-collection-panel"
      extra={
        <Space size={6}>
          <span className="qa-small">{t('news.autoCollect')}</span>
          <Switch
            size="small"
            aria-label={t('news.autoCollect')}
            checked={Boolean(schedule?.enabled)}
            loading={busy === 'stream'}
            disabled={busy !== '' || !status.data}
            onChange={(enabled) => void toggleStream(enabled)}
          />
        </Space>
      }
    >
      <Loadable {...status}>
        <div className="qa-dim qa-small" style={{ marginBottom: 8 }}>
          {schedule?.enabled
            ? t('news.autoCollectOn', {
                n: streamParams.interval_minutes,
                limit: streamParams.limit,
                next: fmtTimeText(schedule.next_run_at),
              })
            : t('news.autoCollectOff')}{' '}
          <Link to="/tasks/schedules" className="qa-link">
            {tn('nav.tasksSchedules')}
          </Link>
        </div>
        <Table
          size="small"
          rowKey="source"
          pagination={false}
          dataSource={rows}
          columns={[
            { title: t('news.colSource'), render: (_, r) => sourceName(r.source) },
            { title: t('news.colTotal'), dataIndex: 'total', width: 90 },
            { title: t('news.col24h'), dataIndex: 'last_24h', width: 90 },
            { title: t('news.colLatest'), width: 170, render: (_, r) => fmtCnTime(r.latest_at) },
            { title: t('news.colLastImport'), render: (_, r) => importText(r.source) },
            {
              title: '',
              width: 110,
              render: (_, r) =>
                (ONE_CLICK as readonly string[]).includes(r.source) ? (
                  <Button size="small" loading={busy === r.source} disabled={busy !== '' || pending} onClick={() => void collect(r.source)}>
                    {t('news.collectNow')}
                  </Button>
                ) : null,
            },
          ]}
        />
        <div className="formal-toolbar" style={{ marginTop: 8 }}>
          <Button size="small" loading={busy === 'watchlist_cninfo'} disabled={busy !== '' || pending} onClick={() => void collect('watchlist_cninfo')}>
            {t('news.collectWatchlist')}
          </Button>
          <span className="qa-dim qa-small">{importText('watchlist_cninfo')}</span>
          <Input
            size="small"
            style={{ width: 190 }}
            aria-label={t('news.collectCode')}
            placeholder={t('news.collectCode')}
            value={code}
            status={code && !CODE.test(code) ? 'error' : undefined}
            onChange={(e) => setCode(e.target.value.trim().toUpperCase())}
          />
          {PER_STOCK.map((source) => (
            <Button
              key={source}
              size="small"
              loading={busy === source}
              disabled={busy !== '' || pending || !CODE.test(code)}
              onClick={() => void collect(source, code)}
            >
              {sourceName(source)} · {t('news.collectNow')}
            </Button>
          ))}
        </div>
        {message && <Alert type={message.type} showIcon message={message.text} style={{ marginTop: 8 }} />}
      </Loadable>
    </Panel>
  )
}
