import { useState } from 'react'
import { Alert, Button, Checkbox, Input, Select, Space, Tag } from 'antd'
import { DeleteOutlined, PlusOutlined, ThunderboltOutlined } from '@ant-design/icons'
import type { TFunction } from 'i18next'
import i18n from '../../i18n'
import { PortfolioDraft, SYNTH_SYMBOLS } from './types'

function normalizePortfolioSymbol(raw: string): string | null {
  const s = raw.trim().toUpperCase()
  if (/^SYNTH_[0-3]$/.test(s)) return s
  if (/^CN:(SH|SZ|BJ):\d{6}$/.test(s)) return s
  const dot = s.match(/^(\d{6})\.(SH|SZ|BJ)$/)
  if (dot) return `CN:${dot[2]}:${dot[1]}`
  const bare = s.match(/^(\d{6})$/)
  if (bare) {
    const code = bare[1]
    const exch = code.startsWith('60') || code.startsWith('68') || code.startsWith('90') ? 'SH' : code.startsWith('8') || code.startsWith('4') ? 'BJ' : 'SZ'
    return `CN:${exch}:${code}`
  }
  return null
}

export function PortfolioTargetEditor({
  t,
  busy,
  weights,
  setWeights,
  maxWeight,
  setMaxWeight,
  turnover,
  setTurnover,
  draft,
  sources,
  excluded,
  setExcluded,
  ack,
  setAck,
  weightsInvalid,
  hasIntegrityError,
  onLoadDraft,
  onOptimize,
  onSave,
}: {
  t: TFunction
  busy: boolean
  weights: Record<string, string>
  setWeights: React.Dispatch<React.SetStateAction<Record<string, string>>>
  maxWeight: string
  setMaxWeight: (v: string) => void
  turnover: string
  setTurnover: (v: string) => void
  draft?: PortfolioDraft
  sources: { id: string; integrity_valid: boolean }[]
  excluded: string[]
  setExcluded: React.Dispatch<React.SetStateAction<string[]>>
  ack: boolean
  setAck: (v: boolean) => void
  weightsInvalid: boolean
  hasIntegrityError: boolean
  onLoadDraft: (id: string) => void
  onOptimize: (method: 'risk_parity' | 'min_variance') => void
  onSave: () => void
}) {
  const zh = i18n.language !== 'en'
  const [newSymbol, setNewSymbol] = useState('')
  const [symErr, setSymErr] = useState('')
  const activeSymbols = Array.from(new Set([...Object.keys(weights)]))

  function addSymbol() {
    const norm = normalizePortfolioSymbol(newSymbol)
    if (!norm) {
      setSymErr(zh ? '请输入有效 A 股代码（如 600519.SH / 000001.SZ / CN:SH:600519）或 SYNTH_0..3' : 'Enter valid A-share code (600519.SH / CN:SH:600519) or SYNTH_0..3')
      return
    }
    setSymErr('')
    setWeights((old) => (norm in old ? old : { ...old, [norm]: '0.2' }))
    setNewSymbol('')
  }

  function removeSymbol(sym: string) {
    setWeights((old) => {
      const next = { ...old }
      delete next[sym]
      return next
    })
  }

  return (
    <>
      <h4 className="formal-subhead">{t('portfolioSave')}</h4>
      <p className="qa-dim formal-note">{t('portfolioWeightsHint')}</p>
      <div className="formal-toolbar" style={{ marginBottom: 8 }}>
        <Input
          style={{ width: 250 }}
          value={newSymbol}
          onChange={(e) => setNewSymbol(e.target.value)}
          onPressEnter={addSymbol}
          disabled={busy}
          placeholder={zh ? '添加真实 A 股代码（如 600519.SH）' : 'Add A-share symbol (e.g. 600519.SH)'}
          aria-label={zh ? '添加组合标的' : 'Add portfolio symbol'}
          data-testid="portfolio-add-symbol-input"
        />
        <Button icon={<PlusOutlined />} disabled={busy || !newSymbol.trim()} onClick={addSymbol} data-testid="portfolio-add-symbol-btn">
          {zh ? '添加标的' : 'Add Symbol'}
        </Button>
        <Button
          size="small"
          disabled={busy}
          onClick={() => setWeights({ SYNTH_0: '.25', SYNTH_1: '.25', SYNTH_2: '0', SYNTH_3: '0' })}
        >
          {zh ? '合成回归标的' : 'Synth Preset'}
        </Button>
        <Button size="small" icon={<ThunderboltOutlined />} disabled={busy} onClick={() => onOptimize('risk_parity')} data-testid="portfolio-opt-rp">
          {zh ? '风险平价优化' : 'Risk Parity'}
        </Button>
        <Button size="small" disabled={busy} onClick={() => onOptimize('min_variance')} data-testid="portfolio-opt-mv">
          {zh ? '最小方差优化' : 'Min Variance'}
        </Button>
      </div>
      {symErr && <Alert type="warning" showIcon message={symErr} style={{ marginBottom: 8 }} />}
      <div className="formal-toolbar" style={{ flexWrap: 'wrap' }}>
        {activeSymbols.map((s) => (
          <Space.Compact key={s}>
            <Input
              type="number"
              min="0"
              max="1"
              step="0.000001"
              addonBefore={
                <span>
                  {s.startsWith('CN:') ? <Tag color="blue" style={{ marginInlineEnd: 4 }}>A</Tag> : null}
                  {s}
                </span>
              }
              aria-label={t('portfolioWeight') + ' ' + s}
              disabled={busy}
              value={weights[s] ?? '0'}
              onChange={(e) => setWeights((old) => ({ ...old, [s]: e.target.value }))}
              style={{ width: 225 }}
            />
            {activeSymbols.length > 1 && (
              <Button icon={<DeleteOutlined />} disabled={busy} onClick={() => removeSymbol(s)} aria-label={'remove ' + s} />
            )}
          </Space.Compact>
        ))}
      </div>
      <div className="formal-toolbar">
        <Input
          aria-label={t('portfolioMaxWeight')}
          addonBefore={t('portfolioMaxWeight')}
          type="number"
          min="0.000001"
          max="1"
          step="0.000001"
          disabled={busy}
          value={maxWeight}
          onChange={(e) => setMaxWeight(e.target.value)}
          style={{ width: 230 }}
        />
        <Input
          aria-label={t('portfolioTurnoverCap')}
          addonBefore={t('portfolioTurnoverCap')}
          type="number"
          min="0.000001"
          max="2"
          step="0.000001"
          disabled={busy}
          value={turnover}
          onChange={(e) => setTurnover(e.target.value)}
          style={{ width: 230 }}
        />
        <Select
          style={{ minWidth: 260 }}
          aria-label={t('portfolioDraft')}
          disabled={busy}
          value={draft?.id ?? ''}
          onChange={onLoadDraft}
          options={[
            { value: '', label: t('portfolioManual') },
            ...sources.map((d) => ({ value: d.id, label: d.id, disabled: !d.integrity_valid })),
          ]}
        />
        <Button type="primary" disabled={busy || weightsInvalid} onClick={onSave}>
          {t('portfolioSave')}
        </Button>
      </div>
      {draft && (
        <>
          <p className="qa-dim formal-note">
            {t('portfolioCutoff')}: {draft.as_of}
          </p>
          <p className="qa-dim formal-note">{t('portfolioSourceHint')}</p>
          <div className="formal-toolbar">
            {draft.instruments.map((s) => (
              <Checkbox
                key={s}
                checked={excluded.includes(s)}
                onChange={(e) => {
                  setExcluded((old) => (e.target.checked ? [...old, s] : old.filter((x) => x !== s)))
                  if (e.target.checked && (SYNTH_SYMBOLS.includes(s) || s.startsWith('CN:')))
                    setWeights((old) => ({ ...old, [s]: '0' }))
                }}
              >
                {t('portfolioExclude')} {s}
              </Checkbox>
            ))}
          </div>
          <Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)}>
            {t('portfolioSourceAck')}
          </Checkbox>
        </>
      )}
      <p className="qa-dim formal-note formal-inner-note">{t('portfolioNoIndustry')}</p>
      {hasIntegrityError && <Alert type="error" showIcon message={t('portfolioIntegrity')} />}
    </>
  )
}
