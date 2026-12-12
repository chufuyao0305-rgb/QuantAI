import { Table, type TableProps } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'

export function DataTable<T extends object>({
  columns,
  dataSource,
  rowKey,
  loading,
  onRowClick,
  size = 'small',
  pagination,
  scroll,
  rowSelection,
  footer,
  testId,
  rowClassName,
  summary,
  emptyText,
}: {
  columns: ColumnsType<T>
  dataSource: T[]
  rowKey: string | ((row: T) => string)
  loading?: boolean
  onRowClick?: (row: T) => void
  size?: 'small' | 'middle'
  pagination?: false | TableProps<T>['pagination']
  scroll?: TableProps<T>['scroll']
  rowSelection?: TableProps<T>['rowSelection']
  footer?: TableProps<T>['footer']
  testId?: string
  rowClassName?: (row: T, index: number) => string
  summary?: TableProps<T>['summary']
  emptyText?: string
}) {
  const { t } = useTranslation()
  return (
    <div className="qa-table alt" data-testid={testId}>
      <Table<T>
        size={size}
        columns={columns}
        dataSource={dataSource}
        rowKey={rowKey as never}
        loading={loading}
        bordered={false}
        showSorterTooltip={false}
        pagination={
          pagination === false
            ? false
            : {
                size: 'small',
                pageSize: 12,
                showSizeChanger: false,
                showTotal: (total) => `${t('common.total')} ${total}`,
                ...(pagination && typeof pagination === 'object' ? pagination : {}),
              }
        }
        scroll={scroll ?? { x: 'max-content' }}
        rowSelection={rowSelection}
        footer={footer}
        summary={summary}
        locale={{ emptyText: emptyText ?? t('common.empty') }}
        onRow={(row) =>
          onRowClick
            ? {
                onClick: () => onRowClick(row),
                className: 'clickable',
              }
            : {}
        }
        rowClassName={rowClassName}
      />
    </div>
  )
}
