import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { WatchlistGroupsPanel } from './watchlist-groups-panel'

export function WatchlistsPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={`${tn('nav.market')} · ${tn('nav.marketWatchlists')}`} desc={tf('desc.marketWatchlists')} status="live">
      <Guard perm="market.read">
        <WatchlistGroupsPanel />
      </Guard>
    </FormalPage>
  )
}
