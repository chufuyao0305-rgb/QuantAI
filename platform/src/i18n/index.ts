import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { zh } from './locales/zh'
import { en } from './locales/en'
import { useAppStore } from '@/store/app'

void i18n.use(initReactI18next).init({
  resources: {
    'zh-CN': { translation: zh },
    'en-US': { translation: en },
  },
  lng: useAppStore.getState().prefs.locale,
  fallbackLng: 'zh-CN',
  interpolation: { escapeValue: false },
  returnNull: false,
})

// 语言切换不重跑研究、不改实体 ID 与 as_of（见 10 规范）
useAppStore.subscribe((state, prev) => {
  if (state.prefs.locale !== prev.prefs.locale) {
    void i18n.changeLanguage(state.prefs.locale)
    document.documentElement.lang = state.prefs.locale
    document.title =
      state.prefs.locale === 'zh-CN' ? 'QuantAI · AI + 量化投研平台原型' : 'QuantAI · AI + quant research prototype'
  }
})

export default i18n
