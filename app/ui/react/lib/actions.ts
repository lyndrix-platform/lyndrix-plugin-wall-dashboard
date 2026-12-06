// Everything a tap can trigger goes through here: the per-entity rules from
// the configuration (read-only rooms, rooms that ask first), the busy marker,
// and the message when something fails. The server enforces the same rules
// again — this layer only keeps the UI from offering what will be refused.
import * as React from 'react'
import type { DashboardConfig } from './api'
import { ApiError, api } from './api'
import { clearBusy, markBusy } from './store'

type Listener = () => void

export interface Toast { key: string; params?: Record<string, string | number>; tone?: 'ok' | 'error' }
export interface PendingConfirm { entityId: string; action: string; data: Record<string, unknown>; room: string }
interface UiState { toast: Toast | null; confirm: PendingConfirm | null }

let state: UiState = { toast: null, confirm: null }
const listeners = new Set<Listener>()
const setState = (patch: Partial<UiState>) => {
  state = { ...state, ...patch }
  listeners.forEach((l) => l())
}
const subscribe = (l: Listener) => {
  listeners.add(l)
  return () => listeners.delete(l)
}
export const useUi = (): UiState => React.useSyncExternalStore(subscribe, () => state)

let config: DashboardConfig | null = null
export const setActionConfig = (next: DashboardConfig | null) => {
  config = next
}

let toastHandle: number | undefined
export function showToast(key: string, params?: Toast['params'], tone: Toast['tone'] = 'error') {
  window.clearTimeout(toastHandle)
  setState({ toast: { key, params, tone } })
  toastHandle = window.setTimeout(() => setState({ toast: null }), 5000)
}

export function errorKey(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === 'readonly') return 'errors.readonly'
    if (err.code === 'ha_unavailable') return 'errors.ha_unavailable'
    if (err.code === 'network' || err.code === 'timeout') return 'errors.network'
    if (err.status === 403) return 'errors.forbidden'
    if (err.code === 'bad_parameter') return 'errors.bad_option'
    if (err.status === 409) return 'errors.not_configured'
  }
  return 'errors.generic'
}

function roomOf(entityId: string): string {
  if (!config) return ''
  for (const room of Object.values(config.rooms)) {
    if (
      room.light === entityId || room.media === entityId ||
      [...room.lights, ...room.switches, ...room.scenes, ...room.covers].some((ref) => ref.entity === entityId)
    ) return room.name
  }
  return ''
}

/** May the UI offer this action at all? */
export function canDo(entityId: string | null | undefined, action: string): boolean {
  if (!entityId || !config) return false
  const rule = config.entities[entityId]
  return !!rule && !rule.readonly && rule.actions.includes(action)
}

export const isReadonly = (entityId: string | null | undefined): boolean =>
  !!entityId && !!config && config.entities[entityId]?.readonly === true

async function send(entityId: string, action: string, data: Record<string, unknown>, confirmed: boolean) {
  markBusy(entityId)
  try {
    await api.action(entityId, action, data, confirmed)
    // The busy marker clears when Home Assistant reports the new state (or
    // after a few seconds) — the tile never shows a state HA has not confirmed.
  } catch (err) {
    clearBusy(entityId)
    showToast(errorKey(err))
  }
}

export function runAction(entityId: string, action: string, data: Record<string, unknown> = {}) {
  const rule = config?.entities[entityId]
  if (!rule) return
  if (rule.readonly) {
    showToast('errors.readonly')
    return
  }
  if (!rule.actions.includes(action)) return
  if (rule.confirm) {
    setState({ confirm: { entityId, action, data, room: roomOf(entityId) } })
    return
  }
  void send(entityId, action, data, false)
}

/**
 * Several actions one after the other, each waiting for the server's answer
 * (manual light: first the automation off, then the lamp on — the other way
 * round the automation could switch the lamp straight off again). Stops at
 * the first refusal. A room that asks first gets one question per action.
 */
export async function runInOrder(steps: [string, string][]) {
  for (const [entityId, action] of steps) {
    const rule = config?.entities[entityId]
    if (!rule || !rule.actions.includes(action)) return
    if (rule.readonly) {
      showToast('errors.readonly')
      return
    }
    if (rule.confirm) {
      runAction(entityId, action)
      continue
    }
    markBusy(entityId)
    try {
      await api.action(entityId, action, {}, false)
    } catch (err) {
      clearBusy(entityId)
      showToast(errorKey(err))
      return
    }
  }
}

export function answerConfirm(ok: boolean) {
  const pending = state.confirm
  setState({ confirm: null })
  if (ok && pending) void send(pending.entityId, pending.action, pending.data, true)
}
