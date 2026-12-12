import React from 'react'
import ReactDOM from 'react-dom/client'
import '@/i18n'
import '@/styles/global.css'
import App from '@/App'
import { applyTheme } from '@/theme/tokens'
import { useAppStore } from '@/store/app'

// 首帧前应用主题，避免闪烁
const initial = useAppStore.getState().prefs
applyTheme(initial.theme, initial.colorConvention)
document.documentElement.lang = initial.locale

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
