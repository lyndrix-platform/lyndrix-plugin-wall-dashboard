import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, ModeConfig, PersonConfig } from '../lib/api'
import { canDo, runAction } from '../lib/actions'
import { clockText, dayMonthText, isOn, isUnavailable, num, weekdayText } from '../lib/format'
import { Icon, weatherIcon } from '../lib/icons'
import { useBusy, useEntity, useLink, useTicking } from '../lib/store'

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
      <span>{t(`weather.${state!.s}`, { defaultValue: state!.s })}</span>
    </div>
  )
}

function ModeButton({ mode }: { mode: ModeConfig }) {
  const state = useEntity(mode.entity)
  const busy = useBusy(mode.entity)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  return (
    <button
      type="button"
      className={`wd-mode wd-press${on ? ' wd-mode--on' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={on}
      disabled={isUnavailable(state) || !canDo(mode.entity, action)}
      onClick={() => runAction(mode.entity, action)}
    >
      <Icon name={mode.icon} size={18} />
      {mode.label}
    </button>
  )
}

function Person({ person }: { person: PersonConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(person.entity)
  const home = state?.s === 'home'
  const name = person.name ?? person.label
  return (
    <div
      className={`wd-av wd-live${home ? '' : ' wd-av--away'}`}
      role="img"
      aria-label={t(home ? 'header.person_home' : 'header.person_away', { name })}
    >
      {person.label}
    </div>
  )
}

function Alarm({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const value = state?.s ?? 'unknown'
  const armed = value.startsWith('armed')
  const tone = value === 'triggered' ? 'down' : value === 'pending' || value === 'arming' ? 'warn' : armed ? 'ok' : ''
  const icon = value === 'triggered' ? 'gpp_maybe' : armed ? 'verified_user' : 'shield'
  return (
    <div
      className={`wd-iconbtn wd-live${tone ? ` wd-iconbtn--${tone}` : ''}`}
      role="img"
      aria-label={t(`alarm.${value}`, { defaultValue: t('alarm.unknown') })}
    >
      <Icon name={icon} size={24} />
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
  const { weather, modes, persons, alarm } = config.header
  return (
    <header className="wd-bar">
      <Clock className="wd-clock" />
      <DateLine />
      {weather && <Weather entity={weather} />}
      <LinkNote />
      {modes.length > 0 && (
        <div className="wd-modes" role="group" aria-label={t('header.modes')}>
          {modes.map((mode) => <ModeButton key={mode.id} mode={mode} />)}
        </div>
      )}
      <div className="wd-who" style={modes.length ? undefined : { marginLeft: 'auto' }}>
        {persons.map((person) => <Person key={person.entity} person={person} />)}
      </div>
      {alarm && <Alarm entity={alarm} />}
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
    </header>
  )
}
