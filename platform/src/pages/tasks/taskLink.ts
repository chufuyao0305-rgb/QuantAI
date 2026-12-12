import type { Task } from '@/mock/types'

/** 任务关联对象的前端路由：仅对已实现详情的实体给跳转，其余回到列表页 */
export function taskRelatedPath(task: Task): string | undefined {
  const id = task.relatedId
  if (!id) return undefined
  switch (task.kind) {
    case 'ai-analysis':
      return `/ai-research/runs/${id}`
    case 'screen-run':
      return `/screening/runs/${id}`
    case 'backtest':
      return `/backtests/${id}`
    case 'factor-evaluation':
      return '/quant/factors'
    case 'quant-training':
      return '/quant/experiments'
    case 'prediction':
      return '/quant/models'
    case 'data-sync':
      return '/data/syncs'
    case 'export':
      return '/reports'
    case 'paper-order':
      return '/paper/orders'
    case 'backup':
      return '/settings/backups'
    case 'alert-test':
      return '/alerts/rules'
  }
}
