import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, ModeConfig, PersonConfig, SystemModeConfig } from '../lib/api'
import { canDo, runAction } from '../lib/actions'
import { clockText, dayMonthText, isOn, isUnavailable, num, weekdayText } from '../lib/format'
import { hasAdmin, openPanel, openingName, useOpenings, useSmokeLevel } from '../lib/house'
import { Icon, weatherIcon } from '../lib/icons'
import { useBusy, useEntity, useLink, useNotices, useSelect, useTicking } from '../lib/store'
import { NOTICE_TONE } from './Panels'

export function Clock({ className }: { className?: string }) {
  const { i18n } = useTranslation('wall_dashboard')
  const text = useTicking(() => clockText(new Date(), i18n.language))
  return <div className={`wd-num ${className ?? ''}`}>{text}</div>
}

function DateLine() {
  const { i18n } = useTranslation('wall_dashboard')
  // Re-renders when the day changes, not every second.
  const dayKey = useTicking(() => new Date().toDateString())
  const now = new Date(dayKey)
  return (
    <div className="wd-date">
      <b>{weekdayText(now, i18n.language)}</b>
      {dayMonthText(now, i18n.language)}
    </div>
  )
}

function Weather({ entity }: { entity: string }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  if (isUnavailable(state)) return null
  const temperature = num(state!.a.temperature, i18n.language)
  return (
    <div className="wd-wx wd-live">
      <Icon name={weatherIcon(state!.s)} size={26} />
      {temperature !== null && <b className="wd-num">{temperature}°</b>}
      {/* The icon shows the sky; the word is for screen readers (the header has no room for it). */}
      <span className="wd-sr">{t(`weather.${state!.s}`, { defaultValue: state!.s })}</span>
    </div>
  )
}

/** The house mode: one option is active, the others are one tap away. */
function SystemMode({ mode }: { mode: SystemModeConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(mode.entity)
  const busy = useBusy(mode.entity)
  const dead = isUnavailable(state)
  const current = dead ? null : state!.s
  const known = mode.options.some((option) => option.value === current)
  const allowed = canDo(mode.entity, 'select_option')
  return (
    <div className={`wd-modes${busy ? ' wd-busy' : ''}`} role="radiogroup" aria-label={t('header.modes')}>
      {/* A mode the helper has but the tablet does not offer (maintenance …) still shows. */}
      {current && !known && <span className="wd-mode wd-mode--on wd-mode--other">{current}</span>}
      {mode.options.map((option) => {
        const on = option.value === current
        const label = option.label ?? option.value
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={on}
            aria-label={label}
            className={`wd-mode wd-press wd-live${on ? ' wd-mode--on' : ' wd-mode--icon'}`}
            disabled={dead || !allowed}
            onClick={() => !on && runAction(mode.entity, 'select_option', { option: option.value })}
          >
            <Icon name={option.icon} size={18} />
            {on && <span>{label}</span>}
          </button>
        )
      })}
    </div>
  )
}

/** A helper next to the house mode ("child asleep"): its name shows while it is on. */
function ModeToggle({ mode, compact }: { mode: ModeConfig; compact: boolean }) {
  const state = useEntity(mode.entity)
  const busy = useBusy(mode.entity)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  const iconOnly = compact && !on
  return (
    <button
      type="button"
      className={`wd-mode wd-toggle wd-press wd-live${on ? ' wd-mode--on wd-toggle--on' : ''}${iconOnly ? ' wd-mode--icon' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={on}
      aria-label={mode.label}
      disabled={isUnavailable(state) || !canDo(mode.entity, action)}
      onClick={() => runAction(mode.entity, action)}
    >
      <Icon name={mode.icon} size={18} />
      {!iconOnly && <span>{mode.label}</span>}
    </button>
  )
}

function Person({ person }: { person: PersonConfig }) {
  const state = useEntity(person.entity)
  const home = state?.s === 'home'
  return <span className={`wd-av wd-live${home ? '' : ' wd-av--away'}`} aria-hidden="true">{person.label}</span>
}

/** Who is home — one button: the house popup shows where everybody is. */
function People({ persons }: { persons: PersonConfig[] }) {
  const { t } = useTranslation('wall_dashboard')
  const ids = persons.map((p) => p.entity)
  const home = useSelect(ids, (get) => ids.filter((id) => get(id)?.s === 'home').length)
  return (
    <button
      type="button"
      className="wd-who wd-press"
      aria-label={t('header.people', { home, count: persons.length })}
      onClick={() => openPanel('house')}
    >
      {persons.map((person) => <Person key={person.entity} person={person} />)}
    </button>
  )
}

/** Alarm system and smoke detectors in one shield. Fire outranks everything. */
function Shield({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(config.header.alarm)
  const smoke = useSmokeLevel(config)
  const value = config.header.alarm ? state?.s ?? 'unknown' : null
  const armed = !!value && value.startsWith('armed')
  let tone = ''
  let icon = armed ? 'verified_user' : 'shield'
  if (smoke === 'fire' || value === 'triggered') {
    tone = 'down'
    icon = smoke === 'fire' ? 'local_fire_department' : 'gpp_maybe'
  } else if (smoke === 'problem' || value === 'pending' || value === 'arming') tone = 'warn'
  else if (armed) tone = 'ok'
  const parts = [
    value ? t(`alarm.${value}`, { defaultValue: t('alarm.unknown') }) : null,
    smoke !== 'none' ? t(`smoke.summary.${smoke}`) : null,
  ].filter(Boolean)
  return (
    <button
      type="button"
      className={`wd-iconbtn wd-press wd-live${tone ? ` wd-iconbtn--${tone}` : ''}`}
      aria-label={`${parts.join(', ')}. ${t('house.open')}`}
      onClick={() => openPanel('house')}
    >
      <Icon name={icon} size={24} />
    </button>
  )
}

/** Open windows and doors, and the newest notice sent by an automation. */
function Chips({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const open = useOpenings(config)
  const notices = useNotices()
  const newest = notices[0]
  if (!open.length && !newest) return null
  const openText = open.length === 1 ? t('header.one_open', { name: openingName(config, open[0]) }) : t('header.many_open', { count: open.length })
  // Both at once: the window chip shrinks to its count, the notice keeps its words.
  const compact = open.length > 0 && !!newest
  return (
    <div className="wd-hchips">
      {open.length > 0 && (
        <button
          type="button" className="wd-hchip wd-hchip--warn wd-press wd-live" onClick={() => openPanel('house')}
          aria-label={compact ? openText : undefined}
        >
          <Icon name="door_open" size={18} />
          <span className="wd-clip wd-num">{compact ? open.length : openText}</span>
        </button>
      )}
      {newest && (
        <button
          type="button"
          className={`wd-hchip wd-press${NOTICE_TONE[newest.level] ? ` wd-hchip--${NOTICE_TONE[newest.level]}` : ''}`}
          onClick={() => openPanel('notices')}
        >
          <Icon name={newest.icon} size={18} />
          <span className="wd-clip">{newest.text}</span>
          {notices.length > 1 && <b className="wd-hchip__n wd-num">+{notices.length - 1}</b>}
        </button>
      )}
    </div>
  )
}

function LinkNote() {
  const { t } = useTranslation('wall_dashboard')
  const link = useLink()
  let key: string | null = null
  if (link.connection === 'retrying') key = 'link.server_lost'
  else if (link.connection === 'open' && link.ha && !link.ha.connected) {
    key = link.ha.phase === 'auth_failed' ? 'link.ha_auth' : link.ha.phase === 'not_configured' ? 'link.ha_setup' : 'link.ha_lost'
  }
  if (!key) return null
  return (
    <div className="wd-linknote" role="status">
      <Icon name="wifi_off" size={18} />
      {t(key)}
    </div>
  )
}

export function Header({
  config, full, kiosk, onToggleFull, onSetup,
}: {
  config: DashboardConfig
  full: boolean
  kiosk: boolean
  onToggleFull: () => void
  onSetup: (() => void) | null
}) {
  const { t } = useTranslation('wall_dashboard')
  const { weather, system_mode: systemMode, modes, persons } = config.header
  const shield = !!config.header.alarm || config.safety.smoke.length > 0 || config.safety.openings.length > 0
  return (
    <header className="wd-bar">
      <Clock className="wd-clock" />
      <DateLine />
      {weather && <Weather entity={weather} />}
      <LinkNote />
      <Chips config={config} />
      <div className="wd-bar__end">
        {systemMode && <SystemMode mode={systemMode} />}
        {modes.length > 0 && !systemMode && (
          <div className="wd-modes" role="group" aria-label={t('header.modes')}>
            {modes.map((mode) => <ModeToggle key={mode.id} mode={mode} compact={false} />)}
          </div>
        )}
        {systemMode && modes.map((mode) => <ModeToggle key={mode.id} mode={mode} compact />)}
        {persons.length > 0 && <People persons={persons} />}
        {shield && <Shield config={config} />}
        {hasAdmin(config) && (
          <button type="button" className="wd-iconbtn wd-press" onClick={() => openPanel('admin')} aria-label={t('admin.open')}>
            <Icon name="dns" size={22} />
          </button>
        )}
        {!kiosk && onSetup && (
          <button type="button" className="wd-iconbtn wd-press" onClick={onSetup} aria-label={t('setup.open')}>
            <Icon name="settings" size={22} />
          </button>
        )}
        {!kiosk && (
          <button
            type="button"
            className="wd-iconbtn wd-press"
            onClick={onToggleFull}
            aria-label={t(full ? 'header.leave_full' : 'header.enter_full')}
          >
            <Icon name={full ? 'fullscreen_exit' : 'fullscreen'} size={22} />
          </button>
        )}
      </div>
    </header>
  )
}
