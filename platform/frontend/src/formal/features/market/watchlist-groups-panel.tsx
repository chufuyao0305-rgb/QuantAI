import { useState } from 'react'
import { Alert, Button, Input, Popconfirm, Select, Space, Table, Tabs, Tag } from 'antd'
import { DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined, StarOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import i18n from '../../i18n'
import { DailyChange, type DailyQuote, type Instrument } from '../shared'

type WatchlistItem = {
  instrument_id: string
  local_symbol: string
  market: string
  note: string
  etag: string
  quote: DailyQuote | null
}

type WatchlistGroup = {
  id: string
  name: string
  items: WatchlistItem[]
}

async function rawRequest(method: string, path: string, body?: unknown, ifMatch?: string) {
  const csrf = document.cookie.match(/(?:^|;\s*)qa_csrf=([^;]+)/)?.[1] ?? ''
  const headers: Record<string, string> = { 'X-CSRF-Token': decodeURIComponent(csrf) }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (ifMatch) headers['If-Match'] = ifMatch
  const res = await fetch('/api/v1/' + path, {
    method,
    credentials: 'include',
    headers,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  })
  const payload = await res.json().catch(() => ({}))
  if (!res.ok) throw payload?.error?.code ?? 'REQUEST_FAILED'
  return payload.data
}

export function WatchlistGroupsPanel() {
  const { api, onExpired } = useFormal()
  const zh = i18n.language !== 'en'
  const groups = useLoad<{ items: WatchlistGroup[] }>('watchlists')
  const instruments = useLoad<{ items: Instrument[] }>('instruments?query=')

  const [activeId, setActiveId] = useState('')
  const [newGroupName, setNewGroupName] = useState('')
  const [renameText, setRenameText] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [pickInstrument, setPickInstrument] = useState('')
  const [noteInput, setNoteInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  const list = groups.data?.items ?? []
  const current = list.find((g) => g.id === activeId) ?? list[0]

  async function createGroup() {
    if (!newGroupName.trim()) return
    setBusy(true)
    setActionError('')
    try {
      const created = await api<WatchlistGroup>('watchlists', { name: newGroupName.trim() })
      setNewGroupName('')
      setActiveId(created.id)
      groups.reload()
    } catch (e) {
      if (e === 'expired') onExpired()
      else setActionError(String(e))
    } finally {
      setBusy(false)
    }
  }

  async function doRename() {
    if (!current || !renameText.trim()) return
    setBusy(true)
    setActionError('')
    try {
      await rawRequest('PATCH', `watchlists/${current.id}`, { name: renameText.trim() })
      setRenaming(false)
      setRenameText('')
      groups.reload()
    } catch (e) {
      setActionError(String(e))
    } finally {
      setBusy(false)
    }
  }

  async function doDeleteGroup(groupId: string) {
    setBusy(true)
    setActionError('')
    try {
      await rawRequest('DELETE', `watchlists/${groupId}`)
      setActiveId('')
      groups.reload()
    } catch (e) {
      setActionError(String(e))
    } finally {
      setBusy(false)
    }
  }

  async function addMember() {
    if (!current || !pickInstrument) return
    setBusy(true)
    setActionError('')
    try {
      const existing = current.items.find((i) => i.instrument_id === pickInstrument)
      await rawRequest(
        'PUT',
        `watchlists/${current.id}/items/${pickInstrument}`,
        { note: noteInput.trim() },
        existing ? `"${existing.etag}"` : undefined,
      )
      setPickInstrument('')
      setNoteInput('')
      groups.reload()
    } catch (e) {
      setActionError(String(e))
    } finally {
      setBusy(false)
    }
  }

  async function removeMember(item: WatchlistItem) {
    if (!current) return
    setBusy(true)
    setActionError('')
    try {
      await rawRequest('DELETE', `watchlists/${current.id}/items/${item.instrument_id}`, undefined, `"${item.etag}"`)
      groups.reload()
    } catch (e) {
      setActionError(String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title={zh ? '自选股分组与行情监控' : 'Watchlist Groups & Live Monitoring'}
      extra={
        <Space>
          <Input
            size="small"
            style={{ width: 170 }}
            placeholder={zh ? '新分组名称（如 核心观察）' : 'New group name'}
            value={newGroupName}
            onChange={(e) => setNewGroupName(e.target.value)}
            onPressEnter={() => void createGroup()}
            disabled={busy}
          />
          <Button size="small" type="primary" icon={<PlusOutlined />} loading={busy} onClick={() => void createGroup()}>
            {zh ? '新建分组' : 'Create Group'}
          </Button>
          <Button size="small" icon={<ReloadOutlined />} onClick={groups.reload}>
            {zh ? '刷新' : 'Reload'}
          </Button>
        </Space>
      }
      testId="watchlist-groups-panel"
    >
      {actionError && <Alert type="error" showIcon message={actionError} style={{ marginBottom: 10 }} />}
      <Loadable loading={groups.loading} error={groups.error} reload={groups.reload}>
        {list.length === 0 ? (
          <Alert
            type="info"
            showIcon
            message={zh ? '暂无自选股分组，请在右上角输入名称创建一个自选分组。' : 'No watchlist groups yet. Create one using the input above.'}
          />
        ) : (
          <>
            <Tabs
              size="small"
              activeKey={current?.id}
              onChange={(key) => {
                setActiveId(key)
                setRenaming(false)
              }}
              items={list.map((g) => ({
                key: g.id,
                label: (
                  <Space size={4}>
                    <StarOutlined />
                    <span>{g.name}</span>
                    <Tag>{g.items.length}</Tag>
                  </Space>
                ),
              }))}
              tabBarExtraContent={
                current && (
                  <Space size={6}>
                    {renaming ? (
                      <>
                        <Input
                          size="small"
                          style={{ width: 140 }}
                          value={renameText}
                          onChange={(e) => setRenameText(e.target.value)}
                          onPressEnter={() => void doRename()}
                        />
                        <Button size="small" type="primary" onClick={() => void doRename()} loading={busy}>
                          {zh ? '保存' : 'Save'}
                        </Button>
                        <Button size="small" onClick={() => setRenaming(false)}>
                          {zh ? '取消' : 'Cancel'}
                        </Button>
                      </>
                    ) : (
                      <Button
                        size="small"
                        icon={<EditOutlined />}
                        onClick={() => {
                          setRenameText(current.name)
                          setRenaming(true)
                        }}
                      >
                        {zh ? '重命名' : 'Rename'}
                      </Button>
                    )}
                    <Popconfirm
                      title={zh ? `确认删除分组「${current.name}」？` : `Delete group "${current.name}"?`}
                      onConfirm={() => void doDeleteGroup(current.id)}
                    >
                      <Button size="small" danger icon={<DeleteOutlined />} loading={busy}>
                        {zh ? '删除分组' : 'Delete'}
                      </Button>
                    </Popconfirm>
                  </Space>
                )
              }
            />

            {current && (
              <>
                <div className="formal-toolbar" style={{ marginBottom: 10 }}>
                  <Select
                    showSearch
                    optionFilterProp="label"
                    style={{ minWidth: 260 }}
                    placeholder={zh ? '选择要加入自选的证券' : 'Select instrument to add'}
                    value={pickInstrument || undefined}
                    onChange={setPickInstrument}
                    disabled={busy}
                    options={(instruments.data?.items ?? []).map((i) => ({
                      value: i.instrument_id,
                      label: `${i.market}:${i.local_symbol} (${i.status})`,
                    }))}
                  />
                  <Input
                    style={{ minWidth: 220, flex: 1 }}
                    placeholder={zh ? '研究备注（可选）' : 'Research note (optional)'}
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    disabled={busy}
                  />
                  <Button type="primary" icon={<PlusOutlined />} disabled={busy || !pickInstrument} onClick={() => void addMember()}>
                    {zh ? '加入分组' : 'Add to Group'}
                  </Button>
                </div>

                <Table<WatchlistItem>
                  className="qa-table"
                  size="small"
                  rowKey="instrument_id"
                  pagination={{ pageSize: 15, hideOnSinglePage: true }}
                  dataSource={current.items}
                  locale={{ emptyText: zh ? '当前分组暂无自选标的' : 'No securities in this group' }}
                  columns={[
                    {
                      title: zh ? '证券' : 'Symbol',
                      dataIndex: 'local_symbol',
                      render: (v: string, r) => (
                        <Link to={'/stocks/' + r.instrument_id} className="qa-link qa-mono">
                          <strong>{r.market}:{v}</strong>
                        </Link>
                      ),
                    },
                    { title: zh ? '交易日' : 'Trade Date', render: (_v, r) => r.quote?.trade_date ?? '—' },
                    { title: zh ? '收盘价' : 'Close', align: 'right', render: (_v, r) => (r.quote?.close !== undefined ? r.quote.close : '—') },
                    { title: zh ? '日涨跌' : 'Change', align: 'right', render: (_v, r) => <DailyChange quote={r.quote ?? undefined} /> },
                    { title: zh ? '成交量' : 'Volume', align: 'right', render: (_v, r) => r.quote?.volume_shares ?? '—' },
                    { title: zh ? '备注' : 'Note', dataIndex: 'note', render: (v: string) => v || <span className="qa-dim">—</span> },
                    {
                      title: zh ? '操作' : 'Actions',
                      width: 170,
                      render: (_v, r) => (
                        <Space size={8}>
                          <Link to={'/ai-research/new?instrument=' + r.instrument_id} className="qa-link qa-small">
                            {zh ? 'AI研报' : 'AI'}
                          </Link>
                          <Popconfirm
                            title={zh ? '从当前分组移除该标的？' : 'Remove from group?'}
                            onConfirm={() => void removeMember(r)}
                          >
                            <Button size="small" type="link" danger style={{ padding: 0, height: 'auto' }}>
                              {zh ? '移除' : 'Remove'}
                            </Button>
                          </Popconfirm>
                        </Space>
                      ),
                    },
                  ]}
                />
              </>
            )}
          </>
        )}
      </Loadable>
    </Panel>
  )
}
