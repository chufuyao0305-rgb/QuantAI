import { Link } from 'react-router-dom'
import { Alert, Button, Space, Spin } from 'antd'
import { ArrowLeftOutlined, ReloadOutlined } from '@ant-design/icons'
import { FormalPage, Guard } from '../../components'
import { Panel } from '../../kit'
import { short, term } from '../shared'
import { usePaperAccountsController } from './accounts-controller'
import { PaperAccountsListView } from './accounts-list-view'
import { PaperAccountDetailPanels } from './accounts-detail-panels'
import { PaperAccountDetailTables } from './accounts-detail-tables'

/* ------------------------------------------------------------------ */
/* 模拟交易账户                                                        */
/* ------------------------------------------------------------------ */
export function PaperAccountsPage() {
  const c = usePaperAccountsController()

  if (!c.accountId) {
    return (
      <PaperAccountsListView
        canRules={c.canRules}
        rules={c.rules}
        items={c.items}
        busy={c.busy}
        error={c.error}
        name={c.name}
        setName={c.setName}
        initial={c.initial}
        setInitial={c.setInitial}
        rule={c.rule}
        setRule={c.setRule}
        pitDatasets={c.pitDatasets}
        pitDatasetId={c.pitDatasetId}
        setPitDatasetId={c.setPitDatasetId}
        mode={c.mode}
        setMode={c.setMode}
        useSynthetic={c.useSynthetic}
        setUseSynthetic={c.setUseSynthetic}
        ruleName={c.ruleName}
        setRuleName={c.setRuleName}
        rate={c.rate}
        setRate={c.setRate}
        minimum={c.minimum}
        setMinimum={c.setMinimum}
        participation={c.participation}
        setParticipation={c.setParticipation}
        onRefresh={() => c.refresh((n) => n + 1)}
        onCreate={c.create}
        onCreateRule={c.createRule}
      />
    )
  }

  return (
    <FormalPage
      title={`${c.tn('nav.paper')} · ${c.tn('nav.paperAccounts')} · ${c.account?.name ?? short(c.accountId, 10)}`}
      desc={c.tf('desc.paperAccounts')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/paper/accounts" className="qa-link">
            <ArrowLeftOutlined /> {c.tf('ui.back')}
          </Link>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            disabled={c.busy}
            onClick={() =>
              void c.action(async () => {
                c.setTask(undefined)
                await c.load(c.accountId!)
              })
            }
          >
            {c.t('paperRefresh')}
          </Button>
        </Space>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="warning" showIcon message={c.t('paperHint')} />
        {c.detailLoading && (
          <Panel>
            <div className="formal-loading">
              <Spin />
            </div>
          </Panel>
        )}
        {c.error && !c.account && <Alert type="error" showIcon message={term(c.t, c.error)} />}
        {c.account && (
          <>
            {c.error && <Alert type="error" showIcon message={term(c.t, c.error)} />}
            <PaperAccountDetailPanels
              account={c.account}
              busy={c.busy}
              task={c.task}
              fmt={c.fmt}
              symbol={c.symbol}
              setSymbol={c.setSymbol}
              side={c.side}
              setSide={c.setSide}
              quantity={c.quantity}
              setQuantity={c.setQuantity}
              price={c.price}
              setPrice={c.setPrice}
              tif={c.tif}
              setTif={c.setTif}
              orderDisabled={c.orderDisabled}
              onAdvance={c.advance}
              onDownload={c.download}
              onCancelPendingTask={c.cancelPendingTask}
              onSubmitOrder={c.submit}
              performance={c.performance}
            />
            <PaperAccountDetailTables
              account={c.account}
              entries={c.entries}
              cursor={c.cursor}
              busy={c.busy}
              fmt={c.fmt}
              onLoadMoreOrders={c.loadMoreOrders}
              onCancelOrder={c.cancelOrder}
              onLoadMoreLedger={c.loadMoreLedger}
            />
          </>
        )}
      </Guard>
    </FormalPage>
  )
}
