import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, EntityRef } from '../lib/api'
import { canDo, runAction } from '../lib/actions'
import { isOn, isUnavailable, num } from '../lib/format'
import { Icon } from '../lib/icons'
import { useBusy, useEntity } from '../lib/store'

function EnergyCard({ card }: { card: NonNullable<DashboardConfig['strip']['energy']> }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const power = useEntity(card.power)
  const price = useEntity(card.price)
  const energy = useEntity(card.month_energy)
  const cost = useEntity(card.month_cost)
  const unit = (state: typeof power, fallback: string) =>
    typeof state?.a.unit_of_measurement === 'string' ? state.a.unit_of_measurement : fallback
  const value = (state: typeof power, digits: number) => (isUnavailable(state) ? null : num(state!.s, i18n.language, digits))
  const watts = value(power, 0)
  const cents = value(price, 1)
  const month = [
    value(energy, 0) !== null ? `${value(energy, 0)} ${unit(energy, 'kWh')}` : null,
    value(cost, 2) !== null ? `${value(cost, 2)} ${unit(cost, '€')}` : null,
  ].filter(Boolean)
  return (
    <div className="wd-card">
      <h3 className="wd-card__h"><Icon name="bolt" size={18} />{t('energy.title')}</h3>
      <div className="wd-big wd-num wd-live">
        {watts ?? '–'} <small>{unit(power, 'W')}</small>
      </div>
      {card.price && (
        <div className="wd-sub wd-num wd-live">{t('energy.price', { value: cents ?? '–', unit: unit(price, 'ct/kWh') })}</div>
      )}
      {month.length > 0 && <div className="wd-sub wd-num wd-live">{t('energy.month', { value: month.join(' · ') })}</div>}
    </div>
  )
}

function DeviceButton({ device }: { device: EntityRef }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(device.entity)
  const busy = useBusy(device.entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  const name = device.name ?? device.entity
  return (
    <button
      type="button"
      className={`wd-dv wd-press wd-live${on ? ' wd-dv--on' : ''}${dead ? ' wd-dv--bad' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={on}
      aria-label={dead ? t('device.unavailable', { name }) : name}
      disabled={dead || !canDo(device.entity, action)}
      onClick={() => runAction(device.entity, action)}
    >
      <Icon name={dead ? 'error' : device.icon ?? 'power'} size={20} />
      <span className="wd-clip">{name}</span>
    </button>
  )
}

function VacuumRow({ vacuum }: { vacuum: EntityRef }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(vacuum.entity)
  // A full robot in its dock needs no number.
  const level = typeof state?.a.battery_level === 'number' ? state.a.battery_level : null
  const battery = level !== null && !(state?.s === 'docked' && level >= 100) ? ` · ${level} %` : ''
  const text = isUnavailable(state)
    ? t('state.unavailable')
    : `${t(`vacuum.${state!.s}`, { defaultValue: state!.s })}${battery}`
  return (
    <div className="wd-vac wd-live">
      <b className="wd-clip">{vacuum.name ?? vacuum.entity}</b>
      <span className="wd-num">{text}</span>
    </div>
  )
}

function VacuumsCard({ vacuums }: { vacuums: EntityRef[] }) {
  const { t } = useTranslation('wall_dashboard')
  const all = (action: string) => vacuums.filter((v) => canDo(v.entity, action))
  const run = (action: string) => all(action).forEach((v) => runAction(v.entity, action))
  return (
    <div className="wd-card">
      <h3 className="wd-card__h"><Icon name="vacuum" size={18} />{t('vacuum.title')}</h3>
      {vacuums.map((vacuum) => <VacuumRow key={vacuum.entity} vacuum={vacuum} />)}
      <div className="wd-btnrow">
        <button type="button" className="wd-press" disabled={!all('start').length} aria-label={t('vacuum.start_all')} onClick={() => run('start')}>
          <Icon name="play_arrow" size={20} />
        </button>
        <button type="button" className="wd-press" disabled={!all('return_to_base').length} aria-label={t('vacuum.dock_all')} onClick={() => run('return_to_base')}>
          <Icon name="home" size={20} />
        </button>
      </div>
    </div>
  )
}

export const Strip = React.memo(function Strip({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  // The calendar lives in the side column (Calendar.tsx).
  const { energy, devices, vacuums } = config.strip
  const cards: React.ReactNode[] = []
  if (energy) cards.push(<EnergyCard key="energy" card={energy} />)
  if (devices.length) {
    cards.push(
      <div className="wd-card" key="devices">
        <h3 className="wd-card__h"><Icon name="outlet" size={18} />{t('device.title')}</h3>
        <div className="wd-devs">{devices.map((device) => <DeviceButton key={device.entity} device={device} />)}</div>
      </div>,
    )
  }
  if (vacuums.length) cards.push(<VacuumsCard key="vacuums" vacuums={vacuums} />)
  if (!cards.length) return null
  // Fewer cards than three share the width evenly instead of leaving a hole.
  const columns = cards.length === 3 ? undefined : { gridTemplateColumns: `repeat(${cards.length}, minmax(0, 1fr))` }
  return <section className="wd-strip" style={columns}>{cards}</section>
})
