import { Button, Result } from 'antd'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

export default function NotFound() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  return (
    <Result
      status="404"
      title={t('page.notFound')}
      subTitle={t('page.notFoundHint')}
      extra={
        <Button type="primary" onClick={() => navigate('/dashboard')} data-testid="button-back-home">
          {t('page.backHome')}
        </Button>
      }
    />
  )
}
