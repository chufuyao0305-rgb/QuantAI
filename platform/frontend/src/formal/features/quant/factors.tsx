import { useTranslation } from 'react-i18next'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { FactorTest } from './factor-test'
import { FactorDecayPanel } from './factor-decay-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 因子版本                                                            */
/* ------------------------------------------------------------------ */
type Dataset = {
  id: string
  name: string
  kind: string
  factor_version: string
  factor_spec: { expressions: Record<string, string>; window_sessions: number; available_at: string; source: string }
  created_at: string
}

type FactorRow = { dataset: string; name: string; formula: string; window: number; available_at: string; source: string }

export function QuantFactorsPage() {
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: Dataset[] }>('datasets')
  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantFactors')}`}
      desc={tf('desc.quantFactors')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="datasets.read">
        <FactorTest datasets={data?.items ?? []}/>
        <FactorDecayPanel />
        <Loadable loading={loading} error={error} reload={reload}>
          <Panel title={tf('ui.factorList')} flush testId="quant-factors-panel">
            <Table<FactorRow>
              className="qa-table"
              rowKey={(r) => r.dataset + '-' + r.name}
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={(data?.items ?? []).flatMap((d) =>
                Object.entries(d.factor_spec.expressions).map(([name, formula]) => ({
                  dataset: d.name,
                  name,
                  formula,
                  window: d.factor_spec.window_sessions,
                  available_at: d.factor_spec.available_at,
                  source: d.factor_spec.source,
                })),
              )}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: tf('ui.datasetName'), dataIndex: 'dataset' },
                { title: t('factorTitle'), dataIndex: 'name' },
                { title: tf('ui.formula'), dataIndex: 'formula', render: (v: string) => <code className="formal-code">{v}</code> },
                { title: t('factorWindow'), dataIndex: 'window', width: 120 },
                { title: t('factorAvailable'), dataIndex: 'available_at', width: 130 },
                { title: t('factorSource'), dataIndex: 'source', width: 130 },
              ]}
            />
          </Panel>
        </Loadable>
      </Guard>
    </FormalPage>
  )
}
