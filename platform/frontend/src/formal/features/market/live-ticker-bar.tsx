import { useEffect, useRef, useState } from 'react'
import { Button, Input, Space, Switch, Tag } from 'antd'
import { PauseCircleOutlined, PlayCircleOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Panel } from '../../kit'
import i18n from '../../i18n'

type StreamQuote = {
  symbol: string
  provider_code?: string | null
  price: number | null
  change_pct: number | null
  as_of?: string | null
  source: string
  live: boolean
}

type StreamFrame = {
  seq?: number
  ts: string
  mode: string
  count: number
  items: StreamQuote[]
}

export function LiveTickerBar({ defaultSymbols = '' }: { defaultSymbols?: string }) {
  const zh = i18n.language !== 'en'
  const [symbolsInput, setSymbolsInput] = useState(defaultSymbols)
  const [active, setActive] = useState(false)
  const [allowLive, setAllowLive] = useState(false)
  const [frame, setFrame] = useState<StreamFrame | null>(null)
  const [status, setStatus] = useState<'idle' | 'connecting' | 'streaming' | 'done' | 'error'>('idle')
  const esRef = useRef<EventSource | null>(null)

  function stop() {
    if (esRef.current) {
      esRef.current.close()
      esRef.current = null
    }
    setActive(false)
    setStatus('idle')
  }

  function start() {
    if (esRef.current) {
      esRef.current.close()
      esRef.current = null
    }
    setActive(true)
    setStatus('connecting')
    const params = new URLSearchParams({
      symbols: symbolsInput.trim(),
      interval: '5',
      max_events: '30',
      allow_live: allowLive ? 'true' : 'false',
    })
    const es = new EventSource('/api/v1/market/quotes/stream?' + params.toString())
    esRef.current = es
    es.addEventListener('quote', (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent).data) as StreamFrame
        setFrame(parsed)
        setStatus('streaming')
      } catch {
        setStatus('error')
      }
    })
    es.addEventListener('done', () => {
      setStatus('done')
      setActive(false)
      es.close()
      esRef.current = null
    })
    es.onerror = () => {
      setStatus('error')
      setActive(false)
      es.close()
      esRef.current = null
    }
  }

  useEffect(() => {
    return () => {
      if (esRef.current) esRef.current.close()
    }
  }, [])

  const statusTag =
    status === 'streaming' ? (
      <Tag color="success">{zh ? `推送中 #${frame?.seq ?? 0}` : `Live #${frame?.seq ?? 0}`}</Tag>
    ) : status === 'connecting' ? (
      <Tag color="processing">{zh ? '连接中…' : 'Connecting…'}</Tag>
    ) : status === 'done' ? (
      <Tag>{zh ? '本轮结束' : 'Completed'}</Tag>
    ) : status === 'error' ? (
      <Tag color="error">{zh ? '连接中断' : 'Disconnected'}</Tag>
    ) : (
      <Tag>{zh ? '未开启' : 'Idle'}</Tag>
    )

  return (
    <Panel
      title={
        <Space size={6}>
          <ThunderboltOutlined />
          <span>{zh ? '盘中实时行情推送通道 (SSE)' : 'Intraday Quote Stream (SSE)'}</span>
          {statusTag}
          {frame && (
            <Tag color={frame.mode === 'live' ? 'volcano' : 'blue'}>
              {frame.mode === 'live' ? (zh ? '腾讯实时' : 'Tencent Live') : zh ? 'PIT 湖快照' : 'PIT Snapshot'}
            </Tag>
          )}
        </Space>
      }
      testId="live-ticker-bar"
      extra={
        <Space size={8} wrap>
          <Input
            size="small"
            style={{ width: 220 }}
            value={symbolsInput}
            onChange={(e) => setSymbolsInput(e.target.value)}
            placeholder={zh ? '代码(逗号分隔, 留空取热门)' : 'Symbols CSV (empty = top lake)'}
            aria-label={zh ? '实时行情订阅代码' : 'Stream symbols'}
          />
          <Space size={4}>
            <Switch size="small" checked={allowLive} onChange={setAllowLive} disabled={active} />
            <span className="qa-small qa-dim">{zh ? '尝试实网' : 'Live'}</span>
          </Space>
          {active ? (
            <Button size="small" icon={<PauseCircleOutlined />} onClick={stop} data-testid="ticker-stop">
              {zh ? '停止' : 'Stop'}
            </Button>
          ) : (
            <Button size="small" type="primary" icon={<PlayCircleOutlined />} onClick={start} data-testid="ticker-start">
              {zh ? '开启 SSE 推送' : 'Start SSE'}
            </Button>
          )}
        </Space>
      }
    >
      {frame && frame.items.length > 0 ? (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {frame.items.map((item) => {
            const pct = item.change_pct
            const color = pct == null ? undefined : pct > 0 ? '#cf1322' : pct < 0 ? '#3f8600' : undefined
            return (
              <div
                key={item.symbol}
                style={{
                  border: '1px solid var(--qa-border, #e5e7eb)',
                  borderRadius: 6,
                  padding: '6px 10px',
                  minWidth: 145,
                }}
              >
                <div className="qa-mono" style={{ fontWeight: 600, fontSize: 12 }}>
                  {item.provider_code || item.symbol}
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 2, fontSize: 12 }}>
                  <span className="qa-mono">{item.price != null ? item.price.toFixed(2) : '—'}</span>
                  <span className="qa-mono" style={{ color }}>
                    {pct != null ? `${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%` : '—'}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        <div className="qa-dim qa-small">
          {zh
            ? '点击「开启 SSE 推送」通过 /api/v1/market/quotes/stream 持续接收行情帧（开启实网时直连腾讯实时行情，否则使用本地 PIT 数据湖快照）。'
            : 'Click Start SSE to stream frames from /api/v1/market/quotes/stream (uses Tencent live quotes when Live is on, otherwise local PIT lake snapshot).'}
        </div>
      )}
    </Panel>
  )
}
