export const SYNTH_SYMBOLS = ['SYNTH_0', 'SYNTH_1', 'SYNTH_2', 'SYNTH_3']

export type PortfolioVersion = {
  id: string
  ordinal: number
  sha256: string
  config: {
    weights: Record<string, string>
    max_weight: string
    max_turnover: string
    cash_weight: string
    source_draft_id: string | null
    excluded_instruments: string[]
    acknowledge_cross_dataset: boolean
    source: { draft_id: string; parent_task_id: string; as_of: string } | null
  }
}

export type RebalanceDetail = {
  id: string
  portfolio_id: string
  sha256: string
  status: string
  can_confirm: boolean
  target: PortfolioVersion
  report: {
    account: { account_id: string; session: number; ledger_sha256: string }
    as_of: string
    equity: string
    available_cash: string
    cash_weight: string
    buy_reserve: string
    sell_proceeds_pending?: string
    turnover_ratio: string
    violations: string[]
    orders: unknown[]
    rows: {
      instrument: string
      weight: string
      price: string
      held: number
      target_quantity: number
      delta: number
      buy_reserve: string
      known_session_capacity: number
    }[]
    source: PortfolioVersion['config']['source']
  }
  confirmation: { orders: { order_id: string; instrument: string }[] } | null
}

export type PortfolioDraft = { id: string; as_of: string; instruments: string[] }
