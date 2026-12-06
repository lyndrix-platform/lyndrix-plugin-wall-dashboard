import React from 'react'
import { useTranslation } from 'react-i18next'
import Wheel from '@uiw/react-color-wheel'
import { type HsvaColor, rgbaToHsva } from '@uiw/color-convert'
import type { DashboardConfig, EntityRef, EntityState, RoomConfig, SensorRef } from '../lib/api'
import { canDo, runAction, runInOrder } from '../lib/actions'
import { brightnessPct, isOn, isUnavailable, minutesSince, num } from '../lib/format'
import { Icon } from '../lib/icons'
import { Stream, serverNow, useBusy, useEntity, useTicking } from '../lib/store'

// ─── Light panel: brightness, white tone, colour ──────────────────────────────

const TEMPERATURES: { kelvin: number; color: string; label: string }[] = [
  { kelvin: 2700, color: '#ffd9a0', label: 'light.warm' },
  { kelvin: 4000, color: '#fff3e0', label: 'light.neutral' },
  { kelvin: 6500, color: '#e6efff', label: 'light.cool' },
]

const PRESETS: { rgb: [number, number, number]; label: string }[] = [
  { rgb: [255, 59, 48], label: 'light.colors.red' },
  { rgb: [255, 149, 0], label: 'light.colors.orange' },
  { rgb: [255, 214, 10], label: 'light.colors.yellow' },
  { rgb: [52, 199, 89], label: 'light.colors.green' },
  { rgb: [10, 132, 255], label: 'light.colors.blue' },
  { rgb: [191, 90, 242], label: 'light.colors.purple' },
]

const COLOR_MODES = ['hs', 'rgb', 'rgbw', 'rgbww', 'xy']
// Wait this long after the last wheel movement before the lamp is told.
const WHEEL_COMMIT_MS = 350

interface LightCaps { dim: boolean; temp: boolean; color: boolean }

function lightCaps(state: EntityState | undefined): LightCaps {
  const modes = Array.isArray(state?.a.supported_color_modes) ? (state!.a.supported_color_modes as unknown[]) : []
  return {
    dim: modes.some((mode) => mode !== 'onoff'),
    temp: modes.includes('color_temp'),
    color: modes.some((mode) => COLOR_MODES.includes(mode as string)),
  }
}

/** The lamp's colour when it is in a colour mode, else null (white light). */
function lampRgb(state: EntityState | undefined): [number, number, number] | null {
  const rgb = state?.a.rgb_color
  if (!isOn(state) || !COLOR_MODES.includes(state!.a.color_mode as string) || !Array.isArray(rgb) || rgb.length !== 3) return null
  return rgb.map((value) => Math.max(0, Math.min(255, Number(value) || 0))) as [number, number, number]
}

function Dimmer({ entity, label, editable, fill }: { entity: string; label: string; editable: boolean; fill: string | null }) {
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const [drag, setDrag] = React.useState<number | null>(null)
  const track = React.useRef<HTMLDivElement>(null)
  const shown = drag ?? (on ? brightnessPct(state) ?? 100 : 0)

  const fromPointer = (event: React.PointerEvent) => {
    const rect = track.current!.getBoundingClientRect()
    return Math.round(Math.min(1, Math.max(0, (rect.bottom - event.clientY) / rect.height)) * 100)
  }
  const commit = (pct: number) => {
    if (pct <= 0) runAction(entity, 'turn_off')
    else runAction(entity, 'turn_on', { brightness_pct: pct })
  }
  const onKey = (event: React.KeyboardEvent) => {
    const step = event.key === 'ArrowUp' || event.key === 'ArrowRight' ? 10 : event.key === 'ArrowDown' || event.key === 'ArrowLeft' ? -10 : 0
    if (!step || !editable) return
    event.preventDefault()
    commit(Math.min(100, Math.max(0, shown + step)))
  }
  return (
    <div
      ref={track}
      className={`wd-vslider wd-live${on || drag ? '' : ' wd-vslider--off'}${editable ? '' : ' wd-vslider--ro'}${fill ? ' wd-vslider--rgb' : ''}${busy ? ' wd-busy' : ''}`}
      // A coloured lamp fills the slider in its own colour.
      style={fill ? ({ '--wd-fill': fill } as React.CSSProperties) : undefined}
      role="slider"
      tabIndex={editable ? 0 : -1}
      aria-label={label}
      aria-orientation="vertical"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={shown}
      aria-disabled={!editable}
      onKeyDown={onKey}
      onPointerDown={(event) => {
        if (!editable) return
        event.currentTarget.setPointerCapture(event.pointerId)
        setDrag(fromPointer(event))
      }}
      onPointerMove={(event) => drag !== null && setDrag(fromPointer(event))}
      onPointerUp={(event) => {
        if (drag === null) return
        commit(fromPointer(event))
        setDrag(null)
      }}
      onPointerCancel={() => setDrag(null)}
    >
      <div className="wd-vslider__fill" style={{ transform: `scaleY(${shown / 100})` }} />
      <div className="wd-vslider__val wd-num">{dead ? '–' : `${shown} %`}</div>
    </div>
  )
}

function WhiteSwatches({ entity, editable }: { entity: string; editable: boolean }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const white = isOn(state) && state!.a.color_mode === 'color_temp'
  const kelvin = white && typeof state!.a.color_temp_kelvin === 'number' ? state!.a.color_temp_kelvin : null
  return (
    <div className="wd-sw">
      {TEMPERATURES.map((item) => (
        <button
          key={item.kelvin}
          type="button"
          className={`wd-swatch wd-press${kelvin !== null && Math.abs(kelvin - item.kelvin) < 350 ? ' wd-swatch--on' : ''}`}
          style={{ background: item.color }}
          aria-label={t(item.label)}
          disabled={!editable}
          onClick={() => runAction(entity, 'turn_on', { color_temp_kelvin: item.kelvin })}
        />
      ))}
    </div>
  )
}

function WheelHandle({ style, color }: { style?: React.CSSProperties; color?: string }) {
  return (
    <div className="wd-wheel__handle" style={{ ...style, top: 0, left: 0 }}>
      <div style={{ background: color }} />
    </div>
  )
}

function ColorPicker({ entity, editable }: { entity: string; editable: boolean }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const current = lampRgb(state)
  const [draft, setDraft] = React.useState<HsvaColor | null>(null)
  const timer = React.useRef<number | undefined>(undefined)
  React.useEffect(() => () => window.clearTimeout(timer.current), [])
  // Whatever Home Assistant reports next replaces the finger's position.
  const reported = current ? current.join(',') : 'white'
  React.useEffect(() => setDraft(null), [reported])

  const base = current ? rgbaToHsva({ r: current[0], g: current[1], b: current[2], a: 1 }) : { h: 0, s: 0, v: 100, a: 1 }
  const shown = { ...(draft ?? base), v: 100 }
  const send = (rgb: [number, number, number]) => runAction(entity, 'turn_on', { rgb_color: rgb })
  return (
    <>
      <div
        className={`wd-wheel wd-live${editable ? '' : ' wd-wheel--ro'}${busy ? ' wd-busy' : ''}`}
        role="img"
        aria-label={t('light.wheel')}
      >
        <Wheel
          width={232}
          height={232}
          color={shown}
          pointer={WheelHandle}
          onChange={(color) => {
            if (!editable) return
            setDraft(color.hsva)
            window.clearTimeout(timer.current)
            timer.current = window.setTimeout(() => send([color.rgb.r, color.rgb.g, color.rgb.b]), WHEEL_COMMIT_MS)
          }}
        />
      </div>
      <div className="wd-cpresets">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="wd-dot wd-press"
            style={{ background: `rgb(${preset.rgb.join(',')})` }}
            aria-label={t(preset.label)}
            disabled={!editable}
            onClick={() => send(preset.rgb)}
          />
        ))}
      </div>
    </>
  )
}

function LightPanel({ entity, title, onBack, backLabel }: {
  entity: string
  title: string
  onBack: (() => void) | null
  backLabel: string
}) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const editable = !dead && canDo(entity, 'turn_on')
  const caps = lightCaps(state)
  const [view, setView] = React.useState<'dim' | 'color'>('dim')
  React.useEffect(() => setView('dim'), [entity])
  const rgb = lampRgb(state)
  const kelvin = on && state!.a.color_mode === 'color_temp' && typeof state!.a.color_temp_kelvin === 'number' ? state!.a.color_temp_kelvin : null
  const status = dead ? t('state.unavailable') : !on ? t('state.off') : rgb ? t('light.color') : kelvin ? t('light.kelvin', { kelvin }) : t('state.on')
  const colorView = caps.color && view === 'color'
  return (
    <div
      className={`wd-panel wd-lp${on ? ' wd-panel--lit' : ''}`}
      style={rgb ? ({ '--wd-glow': `rgb(${rgb.join(',')})` } as React.CSSProperties) : undefined}
    >
      <div className="wd-ptitle">
        <div className="wd-clip">
          <b className="wd-clip">{title}</b>
          <span className="wd-num wd-live">
            {rgb && <i className="wd-cdot" style={{ background: `rgb(${rgb.join(',')})` }} />}
            {status}
          </span>
        </div>
        {onBack ? (
          <button type="button" className="wd-segbtn wd-press" onClick={onBack}>{backLabel}</button>
        ) : (
          <Icon name="lightbulb" size={26} />
        )}
      </div>
      {caps.color && (
        <div className="wd-seg wd-seg--fill" role="tablist">
          {(['dim', 'color'] as const).map((key) => (
            <button
              key={key} type="button" role="tab" aria-selected={view === key}
              className={`wd-segbtn wd-press${view === key ? ' wd-segbtn--on' : ''}`}
              onClick={() => setView(key)}
            >
              {t(key === 'dim' ? 'light.tab_dim' : 'light.tab_color')}
            </button>
          ))}
        </div>
      )}
      {colorView ? (
        <ColorPicker entity={entity} editable={editable} />
      ) : (
        <Dimmer
          entity={entity}
          label={`${title}: ${t('light.tab_dim')}`}
          editable={editable}
          fill={rgb ? `rgb(${rgb.join(',')})` : null}
        />
      )}
      {caps.temp && <WhiteSwatches entity={entity} editable={editable} />}
    </div>
  )
}

// ─── Single lights, sockets, scenes ───────────────────────────────────────────

function SwitchTile({ item, kind, selected, onTune }: {
  item: EntityRef
  kind: 'light' | 'switch'
  selected?: boolean
  onTune?: (entity: string) => void
}) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(item.entity)
  const busy = useBusy(item.entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  const pct = brightnessPct(state)
  const rgb = lampRgb(state)
  const status = dead ? t('state.unavailable') : on ? (pct !== null ? `${pct} %` : t('state.on')) : t('state.off')
  const caps = lightCaps(state)
  // A lamp that can do more than on/off opens its own controls in the panel.
  const tunable = !!onTune && item.entity.startsWith('light.') && !dead && (caps.dim || caps.color)
  const name = item.name ?? item.entity
  return (
    <div className={`wd-ltw${tunable ? ' wd-ltw--tune' : ''}${selected ? ' wd-ltw--sel' : ''}`}>
      <button
        type="button"
        className={`wd-lt wd-press wd-live${on ? ' wd-lt--on' : ''}${rgb ? ' wd-lt--rgb' : ''}${dead ? ' wd-lt--bad' : ''}${busy ? ' wd-busy' : ''}`}
        style={rgb ? ({ '--wd-glow': `rgb(${rgb.join(',')})` } as React.CSSProperties) : undefined}
        aria-pressed={on}
        disabled={dead || !canDo(item.entity, action)}
        onClick={() => runAction(item.entity, action)}
      >
        <Icon name={dead ? 'error' : item.icon ?? (kind === 'light' ? 'lightbulb' : 'outlet')} size={24} />
        <div className="wd-clip">
          <b className="wd-clip">{name}</b>
          <span className="wd-num">{status}</span>
        </div>
      </button>
      {tunable && (
        <button
          type="button"
          className="wd-tune wd-press"
          aria-label={t('light.adjust', { name })}
          aria-pressed={!!selected}
          onClick={() => onTune!(item.entity)}
        >
          <Icon name="tune" size={20} />
        </button>
      )}
    </div>
  )
}

/**
 * Light automation of the room: "Automatik" lets motion switch the light,
 * "Dauerlicht" turns the automation off and the light on, so it stays on
 * (what used to take two steps in Home Assistant).
 */
function AutoLight({ room }: { room: RoomConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const entity = room.auto_light!
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const auto = isOn(state)
  const manual = () => {
    const steps: [string, string][] = [[entity, 'turn_off']]
    if (room.light && canDo(room.light, 'turn_on')) steps.push([room.light, 'turn_on'])
    void runInOrder(steps)
  }
  return (
    <div className={`wd-seg wd-seg--auto${busy ? ' wd-busy' : ''}`} role="radiogroup" aria-label={t('auto.title')}>
      <button
        type="button" role="radio" aria-checked={!dead && auto}
        className={`wd-segbtn wd-press${!dead && auto ? ' wd-segbtn--on' : ''}`}
        disabled={dead || !canDo(entity, 'turn_on')}
        onClick={() => !auto && runAction(entity, 'turn_on')}
      >
        <Icon name="auto_mode" size={16} />{t('auto.auto')}
      </button>
      <button
        type="button" role="radio" aria-checked={!dead && !auto}
        className={`wd-segbtn wd-press${!dead && !auto ? ' wd-segbtn--on wd-segbtn--lamp' : ''}`}
        disabled={dead || !canDo(entity, 'turn_off')}
        onClick={manual}
      >
        <Icon name="lightbulb" size={16} />{t('auto.manual')}
      </button>
    </div>
  )
}

/** Thermostat: current temperature, target with − and +. */
function ClimateRow({ entity }: { entity: string }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const a = state?.a ?? {}
  const target = typeof a.temperature === 'number' ? a.temperature : null
  const current = typeof a.current_temperature === 'number' ? a.current_temperature : null
  const step = typeof a.target_temp_step === 'number' ? a.target_temp_step : 0.5
  const min = typeof a.min_temp === 'number' ? a.min_temp : 5
  const max = typeof a.max_temp === 'number' ? a.max_temp : 30
  const heating = a.hvac_action === 'heating'
  const set = (delta: number) => {
    if (target === null) return
    const next = Math.round(Math.min(max, Math.max(min, target + delta)) / step) * step
    runAction(entity, 'set_temperature', { temperature: Number(next.toFixed(1)) })
  }
  const can = !dead && target !== null && canDo(entity, 'set_temperature')
  return (
    <div className={`wd-media wd-clim wd-live${heating ? ' wd-clim--heat' : ''}${busy ? ' wd-busy' : ''}`}>
      <div className="wd-media__art"><Icon name="thermostat" size={24} /></div>
      <div className="wd-media__txt wd-clip">
        <b>{t('climate.title')}</b>
        <span className="wd-sub wd-clip wd-num">
          {dead ? t('state.unavailable') : t(heating ? 'climate.heating' : 'climate.now', { value: num(current, i18n.language, 1) ?? '–' })}
        </span>
      </div>
      <button type="button" className="wd-mini wd-mini--box wd-press" style={{ width: 48, height: 48 }} aria-label={t('climate.lower')} disabled={!can} onClick={() => set(-step)}>
        <Icon name="remove" size={20} />
      </button>
      <b className="wd-clim__t wd-num">{target === null ? '–' : `${num(target, i18n.language, step < 1 ? 1 : 0)}°`}</b>
      <button type="button" className="wd-mini wd-mini--box wd-press" style={{ width: 48, height: 48 }} aria-label={t('climate.raise')} disabled={!can} onClick={() => set(step)}>
        <Icon name="add" size={20} />
      </button>
    </div>
  )
}

function Media({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const dead = isUnavailable(state)
  const playing = state?.s === 'playing'
  const title = typeof state?.a.media_title === 'string' ? state.a.media_title : null
  const artist = typeof state?.a.media_artist === 'string' ? state.a.media_artist : null
  const line = dead ? t('state.unavailable') : [artist, title].filter(Boolean).join(' · ') || t(playing ? 'media.playing' : 'media.idle')
  const buttons: [string, string, string][] = [
    ['media_previous_track', 'skip_previous', 'media.previous'],
    [playing ? 'media_pause' : 'media_play', playing ? 'pause' : 'play_arrow', playing ? 'media.pause' : 'media.play'],
    ['media_next_track', 'skip_next', 'media.next'],
  ]
  return (
    <div className="wd-media wd-live">
      <div className="wd-media__art"><Icon name="speaker" size={24} /></div>
      <div className="wd-media__txt wd-clip">
        <b>{t('media.title')}</b>
        <span className="wd-sub wd-clip">{line}</span>
      </div>
      {buttons.map(([action, icon, label]) => (
        <button
          key={label} type="button" className="wd-mini wd-mini--box wd-press" style={{ width: 48, height: 48 }}
          aria-label={t(label)} disabled={dead || !canDo(entity, action)} onClick={() => runAction(entity, action)}
        >
          <Icon name={icon} size={20} />
        </button>
      ))}
    </div>
  )
}

// ─── Sensors ──────────────────────────────────────────────────────────────────

const SENSOR_ICON: Record<SensorRef['kind'], string> = {
  temperature: 'thermostat', humidity: 'water_drop', window: 'window', door: 'door_front', motion: 'directions_walk', value: 'info',
}

function SensorValue({ sensor }: { sensor: SensorRef }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const state = useEntity(sensor.entity)
  // Only a motion sensor that is clear shows a relative time, so only that
  // case needs the clock.
  const minutes = useTicking(() =>
    sensor.kind === 'motion' && state && !isOn(state) ? minutesSince(state.lc, serverNow()) ?? -1 : -1,
  )
  let text: string
  if (isUnavailable(state)) text = '–'
  else if (sensor.kind === 'window' || sensor.kind === 'door') text = t(isOn(state) ? 'sensor.open' : 'sensor.closed')
  else if (sensor.kind === 'motion') {
    text = isOn(state) ? t('sensor.motion_now') : minutes < 0 ? t('sensor.clear') : minutes < 1 ? t('sensor.just_now') : minutes < 90 ? t('sensor.minutes_ago', { count: minutes }) : t('sensor.hours_ago', { count: Math.round(minutes / 60) })
  } else {
    const unit = typeof state!.a.unit_of_measurement === 'string' ? ` ${state!.a.unit_of_measurement}` : sensor.kind === 'humidity' ? ' %' : sensor.kind === 'temperature' ? ' °C' : ''
    const value = num(state!.s, i18n.language, sensor.kind === 'temperature' ? 1 : 0)
    text = value !== null ? `${value}${unit}` : state!.s
  }
  return (
    <div className="wd-kv wd-live">
      <Icon name={sensor.icon ?? SENSOR_ICON[sensor.kind]} size={22} />
      <b className="wd-num">{text}</b>
      <span>{sensor.name ?? t(`sensor.kind.${sensor.kind}`)}</span>
    </div>
  )
}

// ─── Covers ───────────────────────────────────────────────────────────────────

function CoverPanel({ covers }: { covers: EntityRef[] }) {
  const { t } = useTranslation('wall_dashboard')
  const [selected, setSelected] = React.useState(covers[0].entity)
  const cover = covers.find((item) => item.entity === selected) ?? covers[0]
  const state = useEntity(cover.entity)
  const busy = useBusy(cover.entity)
  const dead = isUnavailable(state)
  const position = typeof state?.a.current_position === 'number' ? state.a.current_position : state?.s === 'closed' ? 0 : 100
  const closedPct = 100 - position
  const status = dead
    ? t('state.unavailable')
    : state!.s === 'opening' ? t('cover.opening')
    : state!.s === 'closing' ? t('cover.closing')
    : closedPct === 0 ? t('cover.open') : closedPct === 100 ? t('cover.closed') : t('cover.closed_pct', { pct: closedPct })
  const name = cover.name ?? cover.entity
  const buttons: [string, string, string][] = [
    ['open_cover', 'expand_less', 'cover.do_open'],
    ['stop_cover', 'stop', 'cover.do_stop'],
    ['close_cover', 'expand_more', 'cover.do_close'],
  ]
  return (
    <div className="wd-panel">
      <div className="wd-ptitle">
        <div>
          <b>{t('cover.title')}</b>
          <span className="wd-num wd-live">{covers.length > 1 ? `${name} · ${status}` : status}</span>
        </div>
        <Icon name="blinds" size={26} />
      </div>
      {covers.length > 1 && (
        <div className="wd-wins" role="tablist">
          {covers.map((item) => (
            <button
              key={item.entity} type="button" role="tab" aria-selected={item.entity === cover.entity}
              className={`wd-segbtn wd-press${item.entity === cover.entity ? ' wd-segbtn--on' : ''}`}
              onClick={() => setSelected(item.entity)}
            >
              {item.name ?? item.entity}
            </button>
          ))}
        </div>
      )}
      <div className={`wd-cover wd-live${busy ? ' wd-busy' : ''}`}>
        <div className="wd-shutter" role="img" aria-label={`${name}: ${status}`}>
          <div className="wd-shutter__slats" style={{ transform: `scaleY(${dead ? 0 : closedPct / 100})` }} />
        </div>
        <div className="wd-cbtn">
          {buttons.map(([action, icon, label]) => (
            <button
              key={action} type="button" className="wd-press" aria-label={t(label, { name })}
              disabled={dead || !canDo(cover.entity, action)} onClick={() => runAction(cover.entity, action)}
            >
              <Icon name={icon} size={22} />
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

// ─── Popup ────────────────────────────────────────────────────────────────────

function HeadChips({ room }: { room: RoomConfig }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const presence = useEntity(room.presence)
  const temperature = useEntity(room.temperature)
  const humidity = useEntity(room.humidity)
  const climate = [
    isUnavailable(temperature) ? null : `${num(temperature!.s, i18n.language, 1)} °C`,
    isUnavailable(humidity) ? null : `${num(humidity!.s, i18n.language)} %`,
  ].filter(Boolean)
  return (
    <>
      {isOn(presence) && <span className="wd-chip wd-chip--live wd-live"><Icon name="sensors" size={16} />{t('room.presence')}</span>}
      {climate.length > 0 && <span className="wd-chip wd-num wd-live"><Icon name="thermostat" size={16} />{climate.join(' · ')}</span>}
      {room.readonly && <span className="wd-chip wd-chip--lock"><Icon name="lock" size={16} />{t('room.readonly')}</span>}
      {!room.readonly && room.confirm && <span className="wd-chip wd-chip--lock"><Icon name="lock" size={16} />{t('room.confirm')}</span>}
    </>
  )
}

export function RoomPopup({
  room, client, onClose,
}: {
  room: RoomConfig
  config: DashboardConfig
  client: string | null
  onClose: () => void
}) {
  const { t } = useTranslation('wall_dashboard')
  const dialog = React.useRef<HTMLDivElement>(null)

  // The room's own entities are streamed only while its popup is open.
  React.useEffect(() => {
    const stream = new Stream(room.id, client)
    stream.start()
    return () => stream.stop()
  }, [room.id, client])

  React.useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    dialog.current?.focus()
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      previous?.focus?.()
    }
  }, [onClose])

  // A room whose main "light" is a plain switch gets a button, not a dimmer.
  const dimmable = !!room.light && room.light.startsWith('light.')
  // The panel controls the room's light group, or the single lamp picked via
  // its tune button.
  const fallback = dimmable ? room.light! : null
  const [target, setTarget] = React.useState<string | null>(fallback)
  React.useEffect(() => setTarget(fallback), [fallback])
  const picked = target && target !== fallback ? room.lights.find((item) => item.entity === target) : undefined
  const tune = (entity: string) => setTarget((current) => (current === entity ? fallback : entity))
  const switchables = [
    ...(room.light && !dimmable ? [{ item: { entity: room.light, name: room.name } as EntityRef, kind: 'light' as const }] : []),
    ...room.lights.map((item) => ({ item, kind: 'light' as const })),
    ...room.switches.map((item) => ({ item, kind: 'switch' as const })),
  ]
  // The room's own climate sensors lead the value row, then the listed sensors.
  const values: SensorRef[] = [
    ...(room.temperature ? [{ entity: room.temperature, kind: 'temperature' as const }] : []),
    ...(room.humidity ? [{ entity: room.humidity, kind: 'humidity' as const }] : []),
    ...room.sensors.filter((sensor) => sensor.entity !== room.temperature && sensor.entity !== room.humidity),
  ].slice(0, 4)
  const hasMiddle = switchables.length > 0 || !!room.climate || !!room.media || values.length > 0
  const columns = [target ? '270px' : null, 'minmax(0, 1fr)', room.covers.length ? '280px' : null].filter(Boolean).join(' ')
  return (
    <>
      <div className="wd-scrim" onClick={onClose} />
      <div
        ref={dialog} className="wd-pop" role="dialog" aria-modal="true" aria-label={room.name} tabIndex={-1}
        style={{ gridTemplateColumns: columns }}
      >
        <div className="wd-pophead">
          <h2>{room.name}</h2>
          <HeadChips room={room} />
          {room.auto_light && <AutoLight room={room} />}
          <button type="button" className="wd-iconbtn wd-iconbtn--ink wd-press wd-x" onClick={onClose} aria-label={t('common.close')}>
            <Icon name="close" size={24} />
          </button>
        </div>
        {target && (
          <LightPanel
            key={target}
            entity={target}
            title={picked ? picked.name ?? picked.entity : t('light.all')}
            onBack={picked ? () => setTarget(fallback) : null}
            backLabel={fallback ? t('light.back_all') : t('common.close')}
          />
        )}
        <div className="wd-col">
          {switchables.length > 0 && (
            <div className="wd-lights">
              {switchables.slice(0, 6).map(({ item, kind }) => (
                <SwitchTile key={item.entity} item={item} kind={kind} selected={item.entity === target} onTune={tune} />
              ))}
            </div>
          )}
          {room.climate && <ClimateRow entity={room.climate} />}
          {room.media && <Media entity={room.media} />}
          {values.length > 0 && (
            <div className="wd-panel wd-kvs">
              {values.map((sensor) => <SensorValue key={sensor.entity} sensor={sensor} />)}
            </div>
          )}
          {!hasMiddle && <div className="wd-empty">{t('room.empty')}</div>}
        </div>
        {room.covers.length > 0 && <CoverPanel covers={room.covers} />}
      </div>
    </>
  )
}
