import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, PersonConfig, SmokeConfig } from '../lib/api'
import { clockTime, isUnavailable } from '../lib/format'
import { type SmokeLevel, detectorLevel, openingName, problemActive, useFiring, useOpenings, useSmokeLevel } from '../lib/house'
import { Icon } from '../lib/icons'
import { readEntity, useEntity, useSelect } from '../lib/store'
import { Section, Sheet } from './Sheet'

/** "seit 14:20", or "seit Mo., 14:20" when it was not today. */
function useSince(epochSeconds: number | null | undefined): string | null {
  const { t, i18n } = useTranslation('wall_dashboard')
  if (!epochSeconds) return null
  const date = new Date(epochSeconds * 1000)
  const today = new Date().toDateString() === date.toDateString()
  const when = today
    ? clockTime(date, i18n.language)
    : new Intl.DateTimeFormat(i18n.language, { weekday: 'short', hour: '2-digit', minute: '2-digit' }).format(date)
  return t('house.since', { when })
}

/** Name above, state below — a list row that never cuts a name to make room. */
export function Lines({ title, value }: { title: string; value?: string }) {
  return (
    <div className="wd-hrow__t">
      <b className="wd-clip">{title}</b>
      {value && <span className="wd-hrow__v wd-clip">{value}</span>}
    </div>
  )
}

// ─── People ──────────────────────────────────────────────────────────────────

function PersonRow({ person }: { person: PersonConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(person.entity)
  const since = useSince(state?.lc)
  const home = state?.s === 'home'
  const where = isUnavailable(state)
    ? t('house.unknown_place')
    : home ? t('house.home') : state!.s === 'not_home' ? t('house.away') : state!.s
  return (
    <div className={`wd-hrow${home ? '' : ' wd-hrow--away'}`}>
      <span className={`wd-av wd-av--sm${home ? '' : ' wd-av--away'}`} aria-hidden="true">{person.label}</span>
      <Lines title={person.name ?? person.label} value={where} />
      {since && <small className="wd-num">{since}</small>}
    </div>
  )
}

// ─── Alarm system ────────────────────────────────────────────────────────────

function AlarmRow({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const since = useSince(state?.lc)
  const value = state?.s ?? 'unknown'
  const armed = value.startsWith('armed')
  const tone = value === 'triggered' ? 'down' : value === 'pending' || value === 'arming' ? 'warn' : armed ? 'ok' : ''
  return (
    <div className={`wd-hrow${tone ? ` wd-hrow--${tone}` : ''}`}>
      <Icon name={value === 'triggered' ? 'gpp_maybe' : armed ? 'verified_user' : 'shield'} size={22} />
      <Lines title={t(`alarm.${value}`, { defaultValue: t('alarm.unknown') })} />
      {since && <small className="wd-num">{since}</small>}
    </div>
  )
}

// ─── Smoke detectors ─────────────────────────────────────────────────────────

function SmokeRow({ detector, config }: { detector: SmokeConfig; config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const ids = [detector.entity, ...detector.problems]
  const level = useSelect(ids, (get) => detectorLevel(detector, get))
  // Which problem sensors report trouble, by their own name in Home Assistant.
  const problems = useSelect(ids, (get) =>
    detector.problems.filter((id) => problemActive(get(id))).map((id) => problemLabel(id, t)).join(' · '),
  )
  const main = useEntity(detector.entity)
  const room = detector.room ? config.rooms[detector.room]?.name : null
  const text = level === 'fire'
    ? t('smoke.fire')
    : isUnavailable(main) ? t('smoke.offline') : problems || t('smoke.ok')
  return (
    <div className={`wd-hrow wd-hrow--${level === 'fire' ? 'down' : level === 'problem' ? 'warn' : 'ok'}`}>
      <Icon name={level === 'ok' ? 'check_circle' : level === 'fire' ? 'local_fire_department' : 'warning'} size={22} />
      <Lines title={detector.name ?? room ?? detector.entity} value={text} />
      {room && detector.name && <small>{room}</small>}
    </div>
  )
}

/** Battery, fault, end of life … from the sensor id; falls back to a generic word. */
function problemLabel(entityId: string, t: (key: string) => string): string {
  for (const kind of ['battery', 'end_of_life', 'fault', 'self_test', 'online', 'tamper']) {
    if (entityId.includes(kind)) return t(`smoke.problem.${kind}`)
  }
  return t('smoke.problem.other')
}

// ─── Windows and doors ───────────────────────────────────────────────────────

function OpeningRow({ entity, name }: { entity: string; name: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const since = useSince(state?.lc)
  const open = state?.s === 'on'
  const dead = isUnavailable(state)
  return (
    <div className={`wd-hrow${open ? ' wd-hrow--warn' : ''}`}>
      <Icon name={open ? 'door_open' : 'door_front'} size={22} />
      <Lines title={name} value={dead ? t('state.unavailable') : t(open ? 'sensor.open' : 'sensor.closed')} />
      {open && since && <small className="wd-num">{since}</small>}
    </div>
  )
}

export function HousePanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  const open = useOpenings(config)
  // Open ones first, then the rest in configured order.
  const openings = [...config.safety.openings].sort((a, b) => Number(open.includes(b.entity)) - Number(open.includes(a.entity)))
  const { persons, alarm } = config.header
  return (
    <Sheet title={t('house.title')} icon="home" client={client} onClose={onClose}>
      <div className="wd-cols3">
        {(persons.length > 0 || alarm) && (
          <Section title={t('house.people')} icon="groups">
            {persons.map((person) => <PersonRow key={person.entity} person={person} />)}
            {alarm && <AlarmRow entity={alarm} />}
          </Section>
        )}
        {config.safety.smoke.length > 0 && (
          <Section title={t('smoke.title')} icon="local_fire_department">
            {config.safety.smoke.map((detector) => <SmokeRow key={detector.entity} detector={detector} config={config} />)}
          </Section>
        )}
        {openings.length > 0 && (
          <Section title={t('house.openings')} icon="window">
            {openings.map((item) => (
              <OpeningRow key={item.entity} entity={item.entity} name={openingName(config, item.entity)} />
            ))}
          </Section>
        )}
      </div>
    </Sheet>
  )
}

// ─── On the home screen ──────────────────────────────────────────────────────

const SMOKE_ICON: Record<SmokeLevel, string> = { fire: 'local_fire_department', problem: 'warning', ok: 'local_fire_department', none: '' }

/** The small flame on the "all lights" tile: green while every detector is fine. */
export function SmokeBadge({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const level = useSmokeLevel(config)
  if (level === 'none') return null
  return (
    <span className={`wd-tbadge wd-tbadge--${level} wd-live`} role="img" aria-label={t(`smoke.summary.${level}`)}>
      <Icon name={SMOKE_ICON[level]} size={16} />
    </span>
  )
}

/**
 * Smoke: the whole screen, over the night view too. "Gesehen" hides it until
 * a detector goes off again (a new trigger has a new timestamp).
 */
export function SmokeAlarm({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const firing = useFiring(config)
  const [seen, setSeen] = React.useState('')
  if (!firing || firing === seen) return null
  const where = firing.split('|').map((item) => {
    const id = item.slice(0, item.lastIndexOf('@'))
    const detector = config.safety.smoke.find((d) => d.entity === id)
    const room = detector?.room ? config.rooms[detector.room]?.name : null
    return room ?? detector?.name ?? id
  })
  return (
    <div className="wd-fire" role="alertdialog" aria-modal="true" aria-labelledby="wd-fire-title">
      <div className="wd-fire__glow" aria-hidden="true" />
      <Icon name="local_fire_department" size={96} />
      <h2 id="wd-fire-title">{t('smoke.alarm_title')}</h2>
      <p>{where.join(' · ')}</p>
      <button type="button" className="wd-btn wd-press" onClick={() => setSeen(firing)}>{t('smoke.seen')}</button>
    </div>
  )
}

/** Is any detector reporting smoke? (Keeps the night view away.) */
export const useFireActive = (config: DashboardConfig): boolean => useFiring(config) !== ''

/** For the away dialog: names of open windows and doors right now. */
export const openNow = (config: DashboardConfig): string[] =>
  config.safety.openings.filter((o) => readEntity(o.entity)?.s === 'on').map((o) => o.name ?? o.entity)
