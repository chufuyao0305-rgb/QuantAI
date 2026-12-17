import { useParams } from 'react-router-dom'
import { PortfoliosPage } from './list'

export function PortfolioRebalancePage() {
  const { portfolioId = '' } = useParams()
  return <PortfoliosPage key={portfolioId} initialPortfolio={portfolioId} />
}
