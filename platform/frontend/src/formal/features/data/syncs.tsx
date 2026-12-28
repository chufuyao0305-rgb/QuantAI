import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { PitLakePanel } from './pit-lake-panel'

export function DataSyncsPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')

  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSyncs')}`}
      desc={tf('desc.dataSyncs')}
      status="live"
    >
      <Guard perm="snapshots.manage">
        <PitLakePanel />
      </Guard>
    </FormalPage>
  )
}
