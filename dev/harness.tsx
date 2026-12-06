// Preview host: stands in for the Lyndrix shell. It provides the globals the
// plugin bundle expects (React, react-i18next, i18next), loads the plugin's
// own locale files, then loads the real bundle and mounts its PluginApp.
// Query: ?lang=de|en  ?kiosk=1  ?client=<id>
import React from 'react'
import * as ReactDOMClient from 'react-dom/client'
import i18n from 'i18next'
import type { Resource } from 'i18next'
import * as ReactI18next from 'react-i18next'

const w = window as unknown as Record<string, unknown>
const lang = new URLSearchParams(location.search).get('lang') === 'en' ? 'en' : 'de'

async function boot() {
  const resources: Resource = {}
  for (const locale of ['en', lang]) {
    resources[locale] = { wall_dashboard: await (await fetch(`/locales/${locale}.json`)).json() }
  }
  await i18n.use(ReactI18next.initReactI18next).init({
    lng: lang, fallbackLng: 'en', resources, interpolation: { escapeValue: false },
  })
  document.documentElement.lang = lang
  w.__lyndrix_react = React
  w.__lyndrix_react_dom_client = ReactDOMClient
  w.__lyndrix_react_i18next = ReactI18next
  w.__lyndrix_i18n = i18n
  localStorage.setItem('lyndrix_token', 'preview')

  await new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = '/ui_bundle.js'
    script.onload = () => resolve()
    script.onerror = () => reject(new Error('ui_bundle.js not found — run `npm run build`'))
    document.head.appendChild(script)
  })
  const plugin = w.__lyndrix_plugin_lyndrix_plugin_wall_dashboard as { PluginApp: React.ComponentType }
  ReactDOMClient.createRoot(document.getElementById('root')!).render(<plugin.PluginApp />)
}

boot().catch((err) => {
  document.body.textContent = String(err)
})
