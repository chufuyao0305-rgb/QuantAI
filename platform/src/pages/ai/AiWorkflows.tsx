import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { Workflow } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtUsd } from '@/utils/format'

export default function AiWorkflows() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const [activeId, setActiveId] = useState(db.workflows[0]?.id ?? '')
  const active = db.workflows.find((w) => w.id === activeId) ?? db.workflows[0]

  const columns: ColumnsType<Workflow> = useMemo(
    () => [
      {
        title: t('common.name'),
        render: (_v, row) => (
          <a className="qa-link" onClick={() => setActiveId(row.id)}>
            {locale === 'zh-CN' ? row.nameZh : row.nameEn}
          </a>
        ),
      },
      { title: t('common.version'), width: 80, render: (_v, row) => <span className="qa-mono">v{row.version}</span> },
      { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.published ? 'published' : 'draft'} text={row.published ? t('ai.published') : t('ai.unpublished')} /> },
      { title: t('ai.nodes'), width: 80, render: (_v, row) => row.nodes.length },
      { title: t('aiAdmin.costLimit'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtUsd(row.costLimitUsd)}</span> },
    ],
    [locale, t],
  )

  return (
    <>
      <PageHeader
        title={`${t('ai.title')} · ${t('ai.workflows')}`}
        desc={t('ai.workflowReadonly')}
        actions={
          <a className="qa-link qa-small" onClick={() => navigate('/ai-admin/workflows')}>
            {t('nav.aiAdminWorkflows')}
          </a>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('ai.workflows')} flush>
              <DataTable
                rowKey="id"
                columns={columns}
                dataSource={db.workflows}
                pagination={false}
                testId="table-workflows"
                onRowClick={(row) => setActiveId(row.id)}
              />
            </Panel>
            {active ? (
              <Panel title={`${locale === 'zh-CN' ? active.nameZh : active.nameEn} · v${active.version}`} extra={<StatusTag status={active.published ? 'published' : 'draft'} text={active.published ? t('ai.published') : t('ai.unpublished')} />}>
                <FieldGrid
                  items={[
                    { label: t('common.description'), value: locale === 'zh-CN' ? active.descriptionZh : active.descriptionEn },
                    { label: t('aiAdmin.costLimit'), value: <span className="qa-mono">{fmtUsd(active.costLimitUsd)}</span> },
                    { label: t('common.owner'), value: active.createdBy },
                    { label: t('common.createdAt'), value: <span className="qa-mono qa-small">{active.createdAt.slice(0, 19)}</span> },
                  ]}
                />
                <div className="qa-mt12">
                  <DataTable
                    rowKey="key"
                    pagination={false}
                    testId="table-workflow-detail-nodes"
                    columns={[
                      { title: t('ai.nodes'), render: (_v, row) => `${locale === 'zh-CN' ? row.nameZh : row.nameEn}`, width: 160 },
                      { title: t('ai.capabilities'), dataIndex: 'capability', width: 120, render: (v: string) => <Tag bordered={false}>{v}</Tag> },
                      {
                        title: t('ai.tools'),
                        render: (_v, row) => (
                          <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
                            {row.tools.map((tool: string) => (
                              <Tag key={tool} bordered={false} className="qa-mini-tag">
                                {tool}
                              </Tag>
                            ))}
                          </div>
                        ),
                      },
                      { title: t('ai.estCost'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtUsd(row.estCostUsd)}</span> },
                    ]}
                    dataSource={active.nodes}
                  />
                </div>
                <div className="qa-dim qa-small qa-mt8">{t('ai.workflowReadonly')}</div>
              </Panel>
            ) : null}
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}
