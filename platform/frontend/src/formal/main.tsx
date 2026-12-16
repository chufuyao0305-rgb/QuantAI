import React from 'react'
import ReactDOM from 'react-dom/client'
import '@/styles/global.css'
import '@/identity/style.css'
import './formal.css'
import { applyTheme } from '@/theme/tokens'
import { initFormalI18n } from './i18n'
import { FormalRoot } from './session'

// 首帧前应用默认主题，随后由偏好状态接管（原型设计 token 同一来源）。
applyTheme('light', 'cn')
initFormalI18n()

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <FormalRoot />
  </React.StrictMode>,
)
