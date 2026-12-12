import type { Locale } from '@/mock/types'

export function fmtNum(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return value.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function fmtInt(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return Math.round(value).toLocaleString('en-US')
}

export function fmtCompact(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  if (Math.abs(value) >= 1e8) return `${(value / 1e8).toFixed(2)} 亿`
  if (Math.abs(value) >= 1e4) return `${(value / 1e4).toFixed(2)} 万`
  return fmtNum(value, 0)
}

export function fmtPct(value: number | null | undefined, digits = 2, signed = true): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  const sign = signed && value > 0 ? '+' : ''
  return `${sign}${value.toFixed(digits)}%`
}

export function fmtMoney(value: number | null | undefined, currency = 'CNY'): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  const symbol = currency === 'CNY' ? '¥' : currency === 'HKD' ? 'HK$' : '$'
  return `${symbol}${fmtNum(value, 2)}`
}

export function fmtUsd(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `$${fmtNum(value, digits)}`
}

export function fmtDate(value: string | undefined | null, locale: Locale = 'zh-CN'): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value.slice(0, 10)
  return d.toLocaleDateString(locale === 'zh-CN' ? 'zh-CN' : 'en-US', { year: 'numeric', month: '2-digit', day: '2-digit' })
}

export function fmtDateTime(value: string | undefined | null, locale: Locale = 'zh-CN'): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleString(locale === 'zh-CN' ? 'zh-CN' : 'en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
}

export function timeAgo(value: string | undefined, locale: Locale = 'zh-CN'): string {
  if (!value) return '—'
  const diff = Date.now() - new Date(value).getTime()
  const min = Math.round(diff / 60000)
  if (Number.isNaN(min)) return '—'
  if (min < 1) return locale === 'zh-CN' ? '刚刚' : 'just now'
  if (min < 60) return locale === 'zh-CN' ? `${min} 分钟前` : `${min} min ago`
  const hours = Math.round(min / 60)
  if (hours < 24) return locale === 'zh-CN' ? `${hours} 小时前` : `${hours} h ago`
  const days = Math.round(hours / 24)
  return locale === 'zh-CN' ? `${days} 天前` : `${days} d ago`
}

export function signedClass(value: number | undefined | null): string {
  if (value === undefined || value === null || value === 0) return 'flat'
  return value > 0 ? 'up' : 'down'
}

export function dirGlyph(value: number | undefined | null): string {
  if (value === undefined || value === null || value === 0) return '→'
  return value > 0 ? '↑' : '↓'
}

export function pickName<T extends { nameZh: string; nameEn: string }>(item: T | undefined, locale: Locale): string {
  if (!item) return '—'
  return locale === 'zh-CN' ? item.nameZh : item.nameEn
}

export function instrumentName(
  list: Array<{ id: string; symbol: string; nameZh: string; nameEn: string }>,
  id: string,
  locale: Locale,
): string {
  const found = list.find((i) => i.id === id)
  if (!found) return id
  return `${locale === 'zh-CN' ? found.nameZh : found.nameEn} (${found.symbol})`
}

export function percentWidth(value: number, max: number): string {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0
  return `${pct.toFixed(1)}%`
}
