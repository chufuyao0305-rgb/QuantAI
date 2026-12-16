import { Alert, Button, Popconfirm, Select, Segmented, message } from 'antd'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import {
  AsyncBoundary,
  FieldGrid,
  KpiCard,
  PageHeader,
  Panel,
  usePageLoad,
} from '@/components/common'
import { fmtDateTime } from '@/utils/format'

export default function SettingsPreferences() {
  const { t } = useTranslation()
  const prefs = useAppStore((s) => s.prefs)
  const setPrefs = useAppStore((s) => s.setPrefs)
  const resetDemo = useAppStore((s) => s.resetDemo)
  const resetAt = useAppStore((s) => s.resetAt)
  const db = useAppStore((s) => s.db)
  const load = usePageLoad([prefs.locale])

  const densityOptions = [
    { value: 'compact', label: t('settings.compact') },
    { value: 'comfortable', label: t('settings.comfortable') },
  ]

  return (
    <>
      <PageHeader
        title={`${t('settings.title')} · ${t('settings.preferences')}`}
        desc={t('settings.prefHint')}
        actions={
          <Popconfirm
            title={t('header.resetConfirm')}
            okText={t('common.confirm')}
            cancelText={t('common.cancel')}
            onConfirm={() => {
              resetDemo()
              message.success(t('header.resetDone'))
            }}
          >
            <Button size="small" danger data-testid="button-reset-demo">
              {t('header.reset')}
            </Button>
          </Popconfirm>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('settings.language')} value={prefs.locale === 'zh-CN' ? t('locale.zh') : t('locale.en')} />
              <KpiCard label={t('settings.theme')} value={prefs.theme === 'dark' ? t('theme.dark') : t('theme.light')} />
              <KpiCard label={t('settings.convention')} value={prefs.colorConvention === 'cn' ? t('convention.cn') : t('convention.intl')} />
              <KpiCard label={t('common.asOf')} value={fmtDateTime(resetAt, prefs.locale)} foot={`${db.instruments.length} ${t('common.code')}`} />
            </div>

            <div className="qa-grid-2">
              <Panel title={t('settings.preferences')}>
                <div className="qa-col">
                  <div>
                    <div className="qa-field-label">{t('settings.language')}</div>
                    <Segmented
                      value={prefs.locale}
                      onChange={(value) => setPrefs({ locale: value as typeof prefs.locale })}
                      options={[
                        { value: 'zh-CN', label: t('locale.zh') },
                        { value: 'en-US', label: t('locale.en') },
                      ]}
                      data-testid="segmented-locale"
                    />
                  </div>
                  <div>
                    <div className="qa-field-label">{t('settings.theme')}</div>
                    <Segmented
                      value={prefs.theme}
                      onChange={(value) => setPrefs({ theme: value as typeof prefs.theme })}
                      options={[
                        { value: 'dark', label: t('theme.dark') },
                        { value: 'light', label: t('theme.light') },
                      ]}
                      data-testid="segmented-theme"
                    />
                  </div>
                  <div>
                    <div className="qa-field-label">{t('settings.convention')}</div>
                    <Segmented
                      value={prefs.colorConvention}
                      onChange={(value) => setPrefs({ colorConvention: value as typeof prefs.colorConvention })}
                      options={[
                        { value: 'cn', label: t('convention.cn') },
                        { value: 'intl', label: t('convention.intl') },
                      ]}
                      data-testid="segmented-convention"
                    />
                    <div className="qa-dim qa-small" style={{ marginTop: 4 }}>
                      {t('convention.hint')}
                    </div>
                  </div>
                  <div>
                    <div className="qa-field-label">{t('settings.density')}</div>
                    <Segmented
                      value={prefs.density}
                      onChange={(value) => setPrefs({ density: value as typeof prefs.density })}
                      options={densityOptions}
                      data-testid="segmented-density"
                    />
                  </div>
                </div>
              </Panel>

              <Panel title={t('settings.timezone')}>
                <div className="qa-col">
                  <div>
                    <div className="qa-field-label">{t('settings.timezone')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={prefs.timezone}
                      onChange={(value) => setPrefs({ timezone: value })}
                      options={[
                        { value: 'Asia/Shanghai', label: 'Asia/Shanghai (UTC+8)' },
                        { value: 'Asia/Hong_Kong', label: 'Asia/Hong_Kong (UTC+8)' },
                        { value: 'America/New_York', label: 'America/New_York (UTC-5)' },
                        { value: 'Europe/London', label: 'Europe/London (UTC+0)' },
                      ]}
                      data-testid="select-timezone"
                    />
                  </div>
                  <div>
                    <div className="qa-field-label">{t('settings.defaultMarket')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={prefs.defaultMarket}
                      onChange={(value) => setPrefs({ defaultMarket: value })}
                      options={[
                        { value: 'CN', label: 'CN' },
                        { value: 'HK', label: 'HK' },
                        { value: 'US', label: 'US' },
                      ]}
                      data-testid="select-default-market"
                    />
                  </div>
                  <div>
                    <div className="qa-field-label">{t('settings.defaultRange')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={prefs.defaultDateRange}
                      onChange={(value) => setPrefs({ defaultDateRange: value })}
                      options={['1m', '3m', '6m', '1y'].map((v) => ({ value: v, label: v }))}
                      data-testid="select-default-range"
                    />
                  </div>
                  <Alert type="info" showIcon message={t('settings.prefHint')} />
                </div>
              </Panel>
            </div>

            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('settings.language'), value: prefs.locale },
                  { label: t('settings.theme'), value: prefs.theme },
                  { label: t('settings.convention'), value: prefs.colorConvention },
                  { label: t('settings.timezone'), value: prefs.timezone },
                  { label: t('settings.defaultMarket'), value: prefs.defaultMarket },
                  { label: t('settings.defaultRange'), value: prefs.defaultDateRange },
                  { label: t('settings.density'), value: prefs.density },
                  { label: t('common.asOf'), value: fmtDateTime(resetAt, prefs.locale) },
                ]}
              />
              <div className="qa-dim qa-small" style={{ marginTop: 8 }}>
                偏好保存在浏览器 localStorage（key: quantai.prototype.v1），刷新后保留；切换不会重跑研究，也不改变 entity id 与 as_of。
              </div>
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}
