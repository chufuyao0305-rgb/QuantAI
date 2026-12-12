/**
 * 设计 token 单一来源（D-007）。
 * 所有组件与图表只允许引用 CSS 变量或此文件导出的常量，禁止硬编码色值。
 */
import { theme as antdTheme, type ThemeConfig } from 'antd'

export type ThemeMode = 'dark' | 'light'
/** cn = A 股口径（红涨绿跌）；intl = 国际口径（绿涨红跌） */
export type ColorConvention = 'cn' | 'intl'

/** 语义色基线：先定义 A 股口径，国际口径在应用时交换 up/down */
const palette = {
  light: {
    bg: '#f3f5f9',
    panel: '#ffffff',
    panelAlt: '#fbfcfe',
    border: '#e2e8f0',
    borderStrong: '#cbd5e1',
    text: '#0f172a',
    text2: '#475569',
    text3: '#8391a5',
    accent: '#1d4ed8',
    accentSoft: 'rgba(29, 78, 216, 0.08)',
    up: '#d92f45',
    down: '#0f9960',
    flat: '#64748b',
    success: '#0f9960',
    warn: '#b45309',
    danger: '#d92f45',
    info: '#2563eb',
    grid: '#eef2f7',
    hover: '#f1f5fb',
    rowAlt: '#fafbfd',
    chartBg: '#ffffff',
    shadow: '0 1px 2px rgba(15, 23, 42, 0.06), 0 1px 3px rgba(15, 23, 42, 0.08)',
  },
  dark: {
    bg: '#0b1017',
    panel: '#131a22',
    panelAlt: '#171f29',
    border: '#24303d',
    borderStrong: '#33414f',
    text: '#e6edf5',
    text2: '#9fb0c3',
    text3: '#6b7c90',
    accent: '#4d8cff',
    accentSoft: 'rgba(77, 140, 255, 0.14)',
    up: '#ff5c72',
    down: '#21c47b',
    flat: '#8899aa',
    success: '#21c47b',
    warn: '#e0a33a',
    danger: '#ff5c72',
    info: '#4d8cff',
    grid: '#1e2732',
    hover: '#1a232e',
    rowAlt: '#161e27',
    chartBg: '#131a22',
    shadow: '0 1px 2px rgba(0, 0, 0, 0.4), 0 1px 3px rgba(0, 0, 0, 0.3)',
  },
} as const

export const typography = {
  fontFamily:
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
  fontMono: "'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace",
  size: { xs: 11, sm: 12, base: 13, md: 14, lg: 16, xl: 20, xxl: 24, display: 32 },
  lineHeight: { tight: 1.25, normal: 1.5, loose: 1.7 },
}

export const spacing = { xxs: 2, xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 }
export const radius = { sm: 4, base: 6, lg: 8, pill: 999 }
export const layout = { siderWidth: 208, siderCollapsed: 60, headerHeight: 52, tableRowHeight: 38 }

type CssVarMap = Record<string, string>

function toCssVars(mode: ThemeMode, convention: ColorConvention): CssVarMap {
  const p = palette[mode]
  const up = convention === 'cn' ? p.up : p.down
  const down = convention === 'cn' ? p.down : p.up
  return {
    '--qa-bg': p.bg,
    '--qa-panel': p.panel,
    '--qa-panel-alt': p.panelAlt,
    '--qa-border': p.border,
    '--qa-border-strong': p.borderStrong,
    '--qa-text': p.text,
    '--qa-text-2': p.text2,
    '--qa-text-3': p.text3,
    '--qa-accent': p.accent,
    '--qa-accent-soft': p.accentSoft,
    '--qa-up': up,
    '--qa-down': down,
    '--qa-flat': p.flat,
    '--qa-success': p.success,
    '--qa-warn': p.warn,
    '--qa-danger': p.danger,
    '--qa-info': p.info,
    '--qa-grid': p.grid,
    '--qa-hover': p.hover,
    '--qa-row-alt': p.rowAlt,
    '--qa-chart-bg': p.chartBg,
    '--qa-shadow': p.shadow,
    '--qa-font': typography.fontFamily,
    '--qa-font-mono': typography.fontMono,
    '--qa-radius': `${radius.base}px`,
    '--qa-sider': `${layout.siderWidth}px`,
  }
}

export function applyTheme(mode: ThemeMode, convention: ColorConvention): void {
  const root = document.documentElement
  const vars = toCssVars(mode, convention)
  Object.entries(vars).forEach(([key, value]) => root.style.setProperty(key, value))
  root.setAttribute('data-theme', mode)
  root.setAttribute('data-convention', convention)
  root.style.colorScheme = mode
}

export function getAntdTheme(mode: ThemeMode, _convention: ColorConvention): ThemeConfig {
  const p = palette[mode]
  return {
    algorithm: mode === 'dark' ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    token: {
      colorPrimary: p.accent,
      colorInfo: p.info,
      colorSuccess: p.success,
      colorWarning: p.warn,
      colorError: p.danger,
      colorTextBase: p.text,
      colorBgBase: mode === 'dark' ? '#0b1017' : '#ffffff',
      colorBgContainer: p.panel,
      colorBgElevated: p.panel,
      colorBgLayout: p.bg,
      colorBorder: p.border,
      colorBorderSecondary: p.border,
      borderRadius: radius.base,
      fontFamily: typography.fontFamily,
      fontSize: typography.size.base,
      controlHeight: 32,
      wireframe: false,
      colorLink: p.accent,
      colorTextDisabled: p.text3,
    },
    components: {
      Layout: { siderBg: p.panel, headerBg: p.panel, bodyBg: p.bg },
      Menu: {
        itemBg: 'transparent',
        subMenuItemBg: 'transparent',
        itemSelectedBg: p.accentSoft,
        itemSelectedColor: p.accent,
        itemHoverBg: p.hover,
        itemHeight: 34,
        collapsedIconSize: 16,
        iconMarginInlineEnd: 8,
      },
      Table: {
        headerBg: p.panelAlt,
        headerColor: p.text2,
        rowHoverBg: p.hover,
        borderColor: p.border,
        cellPaddingBlockSM: 6,
        cellPaddingInlineSM: 10,
        fontSize: typography.size.sm,
      },
      Card: { colorBgContainer: p.panel, paddingLG: spacing.lg },
      Drawer: { colorBgElevated: p.panel },
      Modal: { contentBg: p.panel, headerBg: p.panel },
      Tabs: { itemColor: p.text2, itemSelectedColor: p.accent, horizontalItemPadding: '8px 0' },
      Tag: { defaultBg: p.panelAlt },
      Segmented: { itemSelectedBg: p.accentSoft, itemSelectedColor: p.accent },
    },
    cssVar: true,
  }
  // 涨跌色不进入 AntD 令牌，由 CSS 变量统一消费，避免主题切换时组件色失配
}
