import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import { buildSeedDb } from '@/mock/seed'
import type { Db, Preferences } from '@/mock/types'
import { tickDb } from '@/mock/engine'

export const DEFAULT_PREFS: Preferences = {
  theme: 'dark',
  locale: 'zh-CN',
  colorConvention: 'cn',
  timezone: 'Asia/Shanghai',
  defaultMarket: 'CN',
  defaultDateRange: '6m',
  density: 'compact',
}

export interface AppStoreState {
  db: Db
  prefs: Preferences
  currentUserId: string
  /** 演示控制：下一次 Mock 请求失败一次，用于展示错误状态 */
  failNextRequest: boolean
  resetAt: string
}

function initialState(): AppStoreState {
  return {
    db: buildSeedDb(),
    prefs: { ...DEFAULT_PREFS },
    currentUserId: 'u-admin',
    failNextRequest: false,
    resetAt: new Date().toISOString(),
  }
}

interface AppStore extends AppStoreState {
  mutate: (fn: (db: Db) => void) => void
  setPrefs: (patch: Partial<Preferences>) => void
  setCurrentUserId: (id: string) => void
  setFailNext: (value: boolean) => void
  consumeFailure: () => boolean
  resetDemo: () => void
  tick: () => void
}

export const useAppStore = create<AppStore>()(
  persist(
    (set, get) => ({
      ...initialState(),
      mutate: (fn) =>
        set((state) => {
          const db = structuredClone(state.db)
          fn(db)
          return { db }
        }),
      setPrefs: (patch) => set((state) => ({ prefs: { ...state.prefs, ...patch } })),
      setCurrentUserId: (id) => set({ currentUserId: id }),
      setFailNext: (value) => set({ failNextRequest: value }),
      consumeFailure: () => {
        if (!get().failNextRequest) return false
        set({ failNextRequest: false })
        return true
      },
      resetDemo: () => set({ ...initialState() }),
      tick: () => {
        const { db } = get()
        const active = db.tasks.some(
          (t) => t.status === 'running' || t.status === 'queued' || t.status === 'cancelling',
        )
        if (!active) return
        set((state) => {
          const next = structuredClone(state.db)
          tickDb(next)
          return { db: next }
        })
      },
    }),
    {
      name: 'quantai.prototype.v1',
      version: 1,
      partialize: (state) => ({
        db: state.db,
        prefs: state.prefs,
        currentUserId: state.currentUserId,
        failNextRequest: state.failNextRequest,
        resetAt: state.resetAt,
      }),
    },
  ),
)

/** 当前用户与其角色（只读角色不得执行运行类操作） */
export function useCurrentUser() {
  const currentUserId = useAppStore((s) => s.currentUserId)
  const members = useAppStore((s) => s.db.members)
  const roles = useAppStore((s) => s.db.roles)
  const member = members.find((m) => m.id === currentUserId)
  const role = roles.find((r) => r.id === member?.roleId)
  return {
    member,
    role,
    readOnly: Boolean(role?.readOnly),
    canRun: Boolean(role && !role.readOnly),
  }
}

/** 便于非组件环境（Mock API）读取当前状态 */
export const getState = () => useAppStore.getState()
