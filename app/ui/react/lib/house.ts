// House-wide state the header, the tiles and the popups share: which popup
// is open, what the smoke detectors say, which windows and doors are open.
import * as React from 'react'
import type { DashboardConfig, EntityState, SmokeConfig } from './api'
import { ValueStore, useSelect } from './store'

// ─── Popups ──────────────────────────────────────────────────────────────────

export type PanelName = 'house' | 'admin' | 'covers' | 'scenes' | 'media' | 'guests' | 'notices' | 'away'
const panel = new ValueStore<PanelName | null>(null)
export const openPanel = (name: PanelName) => panel.set(name)
export const closePanel = () => panel.set(null)
export const usePanel = (): PanelName | null => React.useSyncExternalStore(panel.subscribe, panel.get)

// ─── Smoke detectors ─────────────────────────────────────────────────────────

export type SmokeLevel = 'fire' | 'problem' | 'ok' | 'none'

const dead = (state: EntityState | undefined) => !state || state.s === 'unavailable' || state.s === 'unknown'

/** A problem sensor reports trouble when on — except a connectivity sensor, which is on while all is well. */
export function problemActive(state: EntityState | undefined): boolean {
  if (dead(state)) return false
  return state!.a.device_class === 'connectivity' ? state!.s === 'off' : state!.s === 'on'
}

export function detectorLevel(detector: SmokeConfig, get: (id: string) => EntityState | undefined): SmokeLevel {
  const main = get(detector.entity)
  if (main?.s === 'on') return 'fire'
  if (dead(main) || detector.problems.some((id) => problemActive(get(id)))) return 'problem'
  return 'ok'
}

const smokeIds = (config: DashboardConfig) => config.safety.smoke.flatMap((d) => [d.entity, ...d.problems])

/** Worst state over all detectors. */
export function useSmokeLevel(config: DashboardConfig): SmokeLevel {
  return useSelect(smokeIds(config), (get) => {
    if (!config.safety.smoke.length) return 'none'
    const levels = config.safety.smoke.map((d) => detectorLevel(d, get))
    return levels.includes('fire') ? 'fire' : levels.includes('problem') ? 'problem' : 'ok'
  })
}

/** Detectors that report smoke right now, with the moment each went off ("id@lc|…"). */
export function useFiring(config: DashboardConfig): string {
  return useSelect(
    config.safety.smoke.map((d) => d.entity),
    (get) =>
      config.safety.smoke
        .filter((d) => get(d.entity)?.s === 'on')
        .map((d) => `${d.entity}@${get(d.entity)?.lc ?? 0}`)
        .join('|'),
  )
}

// ─── Windows and doors ───────────────────────────────────────────────────────

/** Entity ids of the configured openings that are open, joined by "|". */
export function useOpenings(config: DashboardConfig): string[] {
  const ids = config.safety.openings.map((o) => o.entity)
  const open = useSelect(ids, (get) => ids.filter((id) => get(id)?.s === 'on').join('|'))
  return React.useMemo(() => (open ? open.split('|') : []), [open])
}

export const openingName = (config: DashboardConfig, id: string): string =>
  config.safety.openings.find((o) => o.entity === id)?.name ?? id

export const hasAdmin = (config: DashboardConfig): boolean =>
  config.admin.nodes.length > 0 || config.admin.apps.length > 0 || config.admin.groups.length > 0 || config.admin.jarvis

export const sceneRooms = (config: DashboardConfig) =>
  Object.values(config.rooms).filter((room) => room.scenes.length > 0)
