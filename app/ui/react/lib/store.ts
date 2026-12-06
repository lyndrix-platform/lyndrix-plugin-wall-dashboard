// A small external store per concern, read with useSyncExternalStore.
//
// The point (README "Performance"): a light changing re-renders the one tile
// that shows it — not the page. Every component subscribes to exactly the
// entity ids it draws; the store hands out a new object only for an entity
// that actually changed, so React's bail-out does the rest.
import * as React from 'react'
import type { EntityDelta, EntityState, LinkStatus, NoticeItem, Snapshot, TimerItem } from './api'
import { API_BASE, api } from './api'

type Listener = () => void

class KeyedStore<T> {
  private values = new Map<string, T>()
  private listeners = new Map<string, Set<Listener>>()

  get = (key: string): T | undefined => this.values.get(key)

  subscribe = (key: string, listener: Listener): (() => void) => {
    let set = this.listeners.get(key)
    if (!set) this.listeners.set(key, (set = new Set()))
    set.add(listener)
    return () => {
      set!.delete(listener)
      if (!set!.size) this.listeners.delete(key)
    }
  }

  set(key: string, value: T | undefined) {
    if (value === undefined) {
      if (!this.values.delete(key)) return
    } else {
      this.values.set(key, value)
    }
    this.listeners.get(key)?.forEach((l) => l())
  }

  keys(): string[] {
    return [...this.values.keys()]
  }
}

export class ValueStore<T> {
  private listeners = new Set<Listener>()
  constructor(private value: T) {}
  get = (): T => this.value
  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }
  set(value: T) {
    if (Object.is(value, this.value)) return
    this.value = value
    this.listeners.forEach((l) => l())
  }
}

// ─── Stores ───────────────────────────────────────────────────────────────────

const entities = new KeyedStore<EntityState>()
/** Entities waiting for Home Assistant to confirm a switch. */
const busy = new KeyedStore<true>()

export type Connection = 'connecting' | 'open' | 'retrying'
export interface LinkState {
  /** the stream between tablet and plugin */
  connection: Connection
  /** the link between plugin and Home Assistant */
  ha: LinkStatus | null
}
const link = new ValueStore<LinkState>({ connection: 'connecting', ha: null })
const timers = new ValueStore<TimerItem[]>([])
const notices = new ValueStore<NoticeItem[]>([])
/** Bumped when the server says the configuration changed. */
const configVersion = new ValueStore<string | null>(null)

/** serverNow − Date.now(), so countdowns survive a wrong tablet clock. */
let skewMs = 0
export const serverNow = (): number => Date.now() + skewMs
const setServerNow = (epochSeconds: number) => {
  skewMs = epochSeconds * 1000 - Date.now()
}

function applyDelta(id: string, delta: EntityDelta | null) {
  if (delta === null) {
    entities.set(id, undefined)
    busy.set(id, undefined)
    return
  }
  const old = entities.get(id)
  const a = { ...(old?.a ?? {}) }
  for (const [key, value] of Object.entries(delta.a ?? {})) {
    if (value === null) delete a[key]
    else a[key] = value
  }
  entities.set(id, { s: delta.s ?? old?.s ?? 'unknown', a, lc: delta.lc ?? old?.lc ?? null })
  busy.set(id, undefined)
}

// ─── Hooks ────────────────────────────────────────────────────────────────────

const noopSubscribe = () => () => {}
const undefinedSnapshot = () => undefined

export function useEntity(id: string | null | undefined): EntityState | undefined {
  const subscribe = React.useCallback((l: Listener) => (id ? entities.subscribe(id, l) : noopSubscribe()), [id])
  return React.useSyncExternalStore(subscribe, id ? () => entities.get(id) : undefinedSnapshot)
}

export function useBusy(id: string | null | undefined): boolean {
  const subscribe = React.useCallback((l: Listener) => (id ? busy.subscribe(id, l) : noopSubscribe()), [id])
  return React.useSyncExternalStore(subscribe, id ? () => busy.get(id) === true : () => false)
}

/**
 * One value derived from several entities (how many windows are open, is a
 * smoke detector firing). Re-renders only when the derived value changes,
 * so `compute` returns a string, number or boolean.
 */
export function useSelect<T extends string | number | boolean>(
  ids: readonly string[],
  compute: (get: (id: string) => EntityState | undefined) => T,
): T {
  const key = ids.join('|')
  const subscribe = React.useCallback(
    (l: Listener) => {
      const offs = key ? key.split('|').map((id) => entities.subscribe(id, l)) : []
      return () => offs.forEach((off) => off())
    },
    [key],
  )
  const ref = React.useRef(compute)
  ref.current = compute
  return React.useSyncExternalStore(subscribe, () => ref.current(entities.get))
}

export const useLink = (): LinkState => React.useSyncExternalStore(link.subscribe, link.get)
export const useTimers = (): TimerItem[] => React.useSyncExternalStore(timers.subscribe, timers.get)
export const useNotices = (): NoticeItem[] => React.useSyncExternalStore(notices.subscribe, notices.get)
export const useConfigVersion = (): string | null => React.useSyncExternalStore(configVersion.subscribe, configVersion.get)

const BUSY_TIMEOUT_MS = 4000
export function markBusy(id: string) {
  busy.set(id, true)
  window.setTimeout(() => busy.set(id, undefined), BUSY_TIMEOUT_MS)
}
export const clearBusy = (id: string) => busy.set(id, undefined)
export const setTimers = (list: TimerItem[]) => timers.set(list)
export const dropNotice = (id: number) => notices.set(notices.get().filter((notice) => notice.id !== id))
export const readEntity = (id: string) => entities.get(id)

// ─── Clock ticks ──────────────────────────────────────────────────────────────
// One interval per resolution, shared by everyone, running only while someone
// listens. Components read a derived string, so they re-render when the text
// they show changes — a clock at minute resolution renders once a minute.

function makeTicker(intervalMs: number) {
  const listeners = new Set<Listener>()
  let handle: number | undefined
  let tick = 0
  return {
    subscribe(listener: Listener) {
      listeners.add(listener)
      if (handle === undefined) {
        handle = window.setInterval(() => {
          tick += 1
          listeners.forEach((l) => l())
        }, intervalMs)
      }
      return () => {
        listeners.delete(listener)
        if (!listeners.size && handle !== undefined) {
          window.clearInterval(handle)
          handle = undefined
        }
      }
    },
    get: () => tick,
  }
}
const seconds = makeTicker(1000)

/** Re-evaluates `compute` every second, re-renders only when its result changes. */
export function useTicking<T extends string | number | boolean>(compute: () => T): T {
  const ref = React.useRef(compute)
  ref.current = compute
  return React.useSyncExternalStore(seconds.subscribe, () => ref.current())
}

// ─── Stream ───────────────────────────────────────────────────────────────────
// EventSource cannot send an Authorization header, so every (re)connect mints
// a fresh one-minute ticket. The browser's own auto-reconnect would reuse the
// expired one — on any error the source is closed and reopened by hand.

const RETRY_MIN_MS = 1000
const RETRY_MAX_MS = 30000
// The server pings every 15 s; three missed pings mean the link is dead even
// if the socket has not noticed (a tablet's Wi-Fi going to sleep).
const SILENCE_MS = 50000

export class Stream {
  private source: EventSource | null = null
  private retry = RETRY_MIN_MS
  private retryHandle: number | undefined
  private watchdog: number | undefined
  private lastEvent = 0
  private seen = new Set<string>()
  private stopped = false

  constructor(private readonly room: string | null, private readonly client: string | null) {}

  start() {
    this.stopped = false
    void this.connect()
    this.watchdog = window.setInterval(() => {
      if (this.source && Date.now() - this.lastEvent > SILENCE_MS) this.reconnect()
    }, 10000)
    document.addEventListener('visibilitychange', this.onVisible)
  }

  stop() {
    this.stopped = true
    window.clearTimeout(this.retryHandle)
    window.clearInterval(this.watchdog)
    document.removeEventListener('visibilitychange', this.onVisible)
    this.source?.close()
    this.source = null
  }

  private onVisible = () => {
    if (document.visibilityState === 'visible' && Date.now() - this.lastEvent > SILENCE_MS) this.reconnect()
  }

  private get isHome() {
    return this.room === null
  }

  private reconnect() {
    this.source?.close()
    this.source = null
    if (this.stopped) return
    if (this.isHome) link.set({ ...link.get(), connection: 'retrying' })
    window.clearTimeout(this.retryHandle)
    this.retryHandle = window.setTimeout(() => void this.connect(), this.retry)
    this.retry = Math.min(this.retry * 2, RETRY_MAX_MS)
  }

  private async connect() {
    if (this.stopped) return
    let ticket: string
    try {
      ticket = (await api.ticket()).ticket
    } catch {
      this.reconnect()
      return
    }
    if (this.stopped) return
    const query = new URLSearchParams({ ticket })
    if (this.room) query.set('room', this.room)
    if (this.client) query.set('client', this.client)
    const source = new EventSource(`${API_BASE}/stream?${query}`)
    this.source = source
    this.lastEvent = Date.now()

    const on = <T,>(name: string, handler: (data: T) => void) =>
      source.addEventListener(name, (event) => {
        this.lastEvent = Date.now()
        try {
          handler(JSON.parse((event as MessageEvent<string>).data) as T)
        } catch (err) {
          console.error('wall-dashboard: bad stream event', name, err)
        }
      })

    on<Snapshot>('snapshot', (snapshot) => {
      this.retry = RETRY_MIN_MS
      setServerNow(snapshot.now)
      // What this stream showed before and the snapshot no longer has is gone.
      for (const id of this.seen) if (!(id in snapshot.entities)) applyDelta(id, null)
      this.seen = new Set(Object.keys(snapshot.entities))
      for (const [id, state] of Object.entries(snapshot.entities)) entities.set(id, state)
      if (this.isHome) {
        link.set({ connection: 'open', ha: snapshot.status })
        if (snapshot.timers) timers.set(snapshot.timers)
        if (snapshot.notices) notices.set(snapshot.notices)
        if (snapshot.etag) configVersion.set(snapshot.etag)
      }
    })
    on<Record<string, EntityDelta | null>>('delta', (delta) => {
      for (const [id, change] of Object.entries(delta)) {
        this.seen.add(id)
        applyDelta(id, change)
      }
    })
    on<LinkStatus>('status', (status) => {
      if (this.isHome) link.set({ ...link.get(), ha: status })
    })
    on<{ now: number; timers: TimerItem[] }>('timers', (payload) => {
      setServerNow(payload.now)
      timers.set(payload.timers)
    })
    on<{ notices: NoticeItem[] }>('notices', (payload) => {
      if (this.isHome) notices.set(payload.notices)
    })
    on<{ etag: string | null }>('config', (payload) => {
      if (this.isHome && payload.etag) configVersion.set(payload.etag)
    })
    on<{ now: number }>('ping', (payload) => setServerNow(payload.now))
    source.onerror = () => {
      if (this.source === source) this.reconnect()
    }
  }
}
