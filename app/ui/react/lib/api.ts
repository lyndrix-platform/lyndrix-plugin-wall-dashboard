// Types and fetch wrapper for the plugin's own API. The tablet talks to
// nothing else — never to Home Assistant.

export const PLUGIN_ID = 'lyndrix.plugin.wall_dashboard'
export const API_BASE = `/api/plugins/${PLUGIN_ID}`
const TOKEN_KEY = 'lyndrix_token'
const REQUEST_TIMEOUT_MS = 15000

// ─── Wire types (mirror app/model/config.py client_view and app/logic/state.py) ─

export interface EntityState {
  /** state string as Home Assistant reports it */
  s: string
  /** forwarded attributes only */
  a: Record<string, unknown>
  /** last change, epoch seconds */
  lc: number | null
}
export type EntityDelta = Partial<Pick<EntityState, 's' | 'lc'>> & { a?: Record<string, unknown> }

export interface EntityRef { entity: string; name?: string | null; icon?: string | null }
export interface SceneRef extends EntityRef { mode?: string | null }
export interface SensorRef extends EntityRef { kind: 'temperature' | 'humidity' | 'window' | 'door' | 'motion' | 'value' }

export interface RoomConfig {
  id: string
  name: string
  icon: string
  readonly: boolean
  confirm: boolean
  light?: string
  presence?: string
  temperature?: string
  humidity?: string
  lights: EntityRef[]
  switches: EntityRef[]
  scenes: SceneRef[]
  covers: EntityRef[]
  media?: string
  sensors: SensorRef[]
  /** The helper the room's light automation checks; off = the light stays as set. */
  auto_light?: string
  climate?: string
}

export interface ModeConfig { id: string; label: string; icon: string; entity: string }
export interface PersonConfig { label: string; name?: string | null; entity: string }
export interface SystemModeConfig { entity: string; options: { value: string; label: string | null; icon: string }[] }
export interface SmokeConfig { entity: string; name?: string | null; room?: string | null; problems: string[] }
export interface CheckView { name: string; icon: string; temperature?: string }
export interface AdminGroupConfig { title: string; icon: string; values: EntityRef[] }

export interface DashboardConfig {
  etag: string
  title: string
  header: {
    weather: string | null
    system_mode: SystemModeConfig | null
    modes: ModeConfig[]
    persons: PersonConfig[]
    alarm: string | null
  }
  house: { lights: string | null; covers: string | null; light_groups: EntityRef[] }
  tiles: string[]
  rooms: Record<string, RoomConfig>
  strip: {
    calendar?: { entities: string[]; days: number; waste?: string }
    energy?: { power?: string; price?: string; month_energy?: string; month_cost?: string }
    devices: EntityRef[]
    vacuums: EntityRef[]
  }
  tasks: { id: string; label: string }[]
  night: {
    mode_entity?: string
    system_modes?: string[]
    start?: string
    end?: string
    brightness: number
    wake_seconds: number
    values: { entity: string; icon: string; label?: string }[]
  }
  safety: { smoke: SmokeConfig[]; openings: EntityRef[] }
  media: { players: EntityRef[] }
  admin: { nodes: CheckView[]; apps: CheckView[]; groups: AdminGroupConfig[]; jarvis: boolean }
  guests: { wifi?: string; pairdrop?: string; text?: string } | null
  away: { steps: { entity: string; action: string; name: string | null }[]; check_openings: boolean } | null
  /** What the UI may offer per entity. The server checks every action again. */
  entities: Record<string, { actions: string[]; readonly: boolean; confirm: boolean }>
  tablet: { client_id: string; name: string; room: string | null } | null
}

export interface LinkStatus { phase: string; connected: boolean; error: string | null }

export interface TimerItem {
  id: number
  label: string
  room: string | null
  client_id: string | null
  duration_seconds: number
  started_at: number
  ends_at: number
  finished: boolean
  source: string
}

export interface NoticeItem {
  id: number
  key: string | null
  text: string
  icon: string
  level: 'info' | 'ok' | 'warn' | 'alert'
  room: string | null
  created_at: number
  expires_at: number | null
}

export interface Snapshot {
  now: number
  etag: string | null
  status: LinkStatus
  entities: Record<string, EntityState>
  timers?: TimerItem[]
  notices?: NoticeItem[]
}

export interface CheckResult { name: string; ok: boolean; ms?: number; detail: string | null }
export interface AdminStatus { now: number; nodes: CheckResult[]; apps: CheckResult[] }
export type PipelineStatus = 'open' | 'work' | 'waiting' | 'review'
export interface Pipeline {
  configured: boolean
  tasks: { title: string; status: PipelineStatus; project: string }[]
  error?: string
  errors?: string[]
}

export interface StatusView {
  ready: boolean
  configured: boolean
  config_errors: string[]
  settings: {
    ha_url_set: boolean
    ha_token_set: boolean
    demo_mode: boolean
    vikunja_set?: boolean
    notify_token_set?: boolean
  }
  ha: LinkStatus
}

export interface TaskList {
  id: string
  label: string
  count: number
  items: { summary: string; due?: string | null }[]
  error?: string
}
export interface CalendarEvent { summary: string; start: string; end: string | null; all_day: boolean }

/** Where this tablet's Jarvis satellite listens (`POST /jarvis/session`). */
export type JarvisSession =
  | { configured: true; url: string; token: string; client: string; proto: number; sample_rate: number }
  | { configured: false; reason: string }

// ─── Fetch wrapper ────────────────────────────────────────────────────────────

export class ApiError extends Error {
  status: number
  /** machine-readable reason from the plugin (`readonly`, `ha_unavailable`, …) */
  code: string | null
  /** line-by-line problems of a rejected configuration */
  errors: string[]
  constructor(status: number, message: string, code: string | null = null, errors: string[] = []) {
    super(message)
    this.status = status
    this.code = code
    this.errors = errors
  }
}

// In-SPA redirect the shell's router picks up — not a full reload.
function spaRedirect(path: string) {
  window.history.pushState({}, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem(TOKEN_KEY)
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(init.headers as Record<string, string> | undefined),
  }
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, headers, signal: controller.signal })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw new ApiError(0, 'timeout', 'timeout')
    throw new ApiError(0, 'network', 'network')
  } finally {
    window.clearTimeout(timer)
  }
  if (res.status === 401) {
    localStorage.removeItem(TOKEN_KEY)
    spaRedirect('/login')
    throw new ApiError(401, 'Unauthorized', 'unauthorized')
  }
  if (!res.ok) {
    let message = `HTTP ${res.status}`
    let code: string | null = null
    let errors: string[] = []
    try {
      const body = (await res.json()) as { detail?: string | { message?: string; code?: string; errors?: string[] } }
      if (typeof body.detail === 'string') message = body.detail
      else if (body.detail) {
        message = body.detail.message ?? message
        code = body.detail.code ?? null
        errors = body.detail.errors ?? []
      }
    } catch { /* not JSON */ }
    throw new ApiError(res.status, message, code, errors)
  }
  return res.json() as Promise<T>
}

const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) })

/** A picture from the plugin (QR codes), as an object URL the caller revokes. */
async function apiPicture(path: string): Promise<string> {
  const token = localStorage.getItem(TOKEN_KEY)
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      signal: controller.signal,
    })
    if (!res.ok) throw new ApiError(res.status, `HTTP ${res.status}`)
    return URL.createObjectURL(await res.blob())
  } catch (err) {
    if (err instanceof ApiError) throw err
    throw new ApiError(0, 'network', 'network')
  } finally {
    window.clearTimeout(timer)
  }
}

export const api = {
  config: (client: string | null) =>
    apiFetch<DashboardConfig>(`/config${client ? `?client=${encodeURIComponent(client)}` : ''}`),
  ticket: () => apiFetch<{ ticket: string; expires_in: number }>('/stream/ticket', { method: 'POST' }),
  jarvisSession: (client: string) =>
    apiFetch<JarvisSession>(`/jarvis/session?client=${encodeURIComponent(client)}`, { method: 'POST' }),
  action: (entity_id: string, action: string, data: Record<string, unknown> = {}, confirmed = false) =>
    apiFetch<{ ok: boolean }>('/action', post({ entity_id, action, data, confirmed })),
  createTimer: (label: string, seconds: number, client_id: string | null, room: string | null) =>
    apiFetch<{ timer: TimerItem }>('/timers', post({ label, seconds, client_id, room })),
  deleteTimer: (id: number) => apiFetch<{ status: string }>(`/timers/${encodeURIComponent(String(id))}`, { method: 'DELETE' }),
  rawConfig: () => apiFetch<{ yaml: string; etag: string; updated_by: string }>('/config/raw'),
  validateConfig: (yaml: string) =>
    apiFetch<{ valid: boolean; errors: string[]; summary?: Record<string, number> }>('/config/validate', post({ yaml })),
  saveConfig: (yaml: string) =>
    apiFetch<{ status: string; etag: string; rooms: number }>('/config', { method: 'PUT', body: JSON.stringify({ yaml }) }),
  status: () => apiFetch<StatusView>('/status'),
  tasks: () => apiFetch<{ lists: TaskList[] }>('/tasks'),
  calendar: () => apiFetch<{ events: CalendarEvent[]; errors: string[] }>('/calendar'),
  away: () => apiFetch<{ ok: boolean; steps: { entity: string; ok: boolean }[] }>('/away', { method: 'POST' }),
  adminStatus: () => apiFetch<AdminStatus>('/admin/status'),
  pipeline: () => apiFetch<Pipeline>('/admin/pipeline'),
  dismissNotice: (id: number) => apiFetch<{ status: string }>(`/notices/${encodeURIComponent(String(id))}`, { method: 'DELETE' }),
  picture: (entity: string) => apiPicture(`/image/${encodeURIComponent(entity)}`),
}
