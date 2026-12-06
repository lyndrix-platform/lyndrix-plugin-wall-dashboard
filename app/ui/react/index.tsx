// Entry point for the plugin UI bundle.
// Built as an IIFE by vite.ui.config.ts; the shell's PluginHost reads
// window.__lyndrix_plugin_<safe id> after loading the script.
import PluginApp from './PluginApp'

// URL: /apps/lyndrix-plugin-wall_dashboard/wall
;(window as unknown as Record<string, unknown>)['__lyndrix_plugin_lyndrix_plugin_wall_dashboard'] = {
  PluginApp,
  pluginRoutes: [{ path: '/wall', label: 'Wall Dashboard', icon: 'dashboard', sidebar_visible: true }],
}
