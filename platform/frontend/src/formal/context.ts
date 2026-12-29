import { createContext, useContext } from 'react'
import type { ColorConvention, ThemeMode } from '@/theme/tokens'

export type Api = <T>(path: string, body?: object, key?: string, method?: 'POST' | 'PUT' | 'PATCH' | 'DELETE', tag?: string) => Promise<T>
export type Person = { id: string; login: string; role: string }
export type Session = {
  user: Person
  workspace_id: string
  permissions: string[]
  workspaces: { id: string; name: string; role: string }[]
}
export type Prefs = {
  theme: ThemeMode
  locale: 'zh' | 'en'
  convention: ColorConvention
  timezone: string
  defaultMarket: 'CN'
  defaultDateRange: '1m' | '3m' | '6m' | '1y'
  density: 'compact' | 'comfortable'
}

export type FormalContextValue = {
  api: Api
  session: Session
  space: string
  user: string
  role: string
  permissions: string[]
  can: (permission?: string) => boolean
  onExpired: () => void
  switchWorkspace: (id: string) => void
  logout: (all?: boolean) => void
  busy: boolean
  prefs: Prefs
  setPrefs: (patch: Partial<Prefs>) => void
}

export const FormalContext = createContext<FormalContextValue | undefined>(undefined)

export function useFormal(): FormalContextValue {
  const value = useContext(FormalContext)
  if (!value) throw new Error('FormalContext is missing')
  return value
}
