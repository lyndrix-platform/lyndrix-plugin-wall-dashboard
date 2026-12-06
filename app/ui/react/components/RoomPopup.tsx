import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, EntityRef, RoomConfig, SceneRef, SensorRef } from '../lib/api'
import { canDo, runAction } from '../lib/actions'
import { brightnessPct, isOn, isUnavailable, minutesSince, num } from '../lib/format'
import { Icon } from '../lib/icons'
import { Stream, serverNow, useBusy, useEntity, useTicking } from '../lib/store'

// ─── Group brightness ─────────────────────────────────────────────────────────

const TEMPERATURES: { kelvin: number; color: string; label: string }[] = [
  { kelvin: 2700, color: '#ffd9a0', label: 'light.warm' },
  { kelvin: 4000, color: '#fff3e0', label: 'light.neutral' },
  { kelvin: 6500, color: '#e6efff', label: 'light.cool' },
]

function BrightnessPanel({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const editable = !dead && canDo(entity, 'turn_on')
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
  const kelvin = typeof state?.a.color_temp_kelvin === 'number' ? state.a.color_temp_kelvin : null
  const modes = Array.isArray(state?.a.supported_color_modes) ? (state!.a.supported_color_modes as unknown[]) : []
  const tunable = modes.includes('color_temp')

  return (
    <div className={`wd-panel${on ? ' wd-panel--lit' : ''}`}>
      <div className="wd-ptitle">
        <div>
          <b>{t('light.all')}</b>
          <span className="wd-num wd-live">
            {dead ? t('state.unavailable') : !on ? t('state.off') : kelvin ? t('light.kelvin', { kelvin }) : t('state.on')}
          </span>
        </div>
        <Icon name="lightbulb" size={26} />
      </div>
      <div
        ref={track}
        className={`wd-vslider wd-live${on || drag ? '' : ' wd-vslider--off'}${editable ? '' : ' wd-vslider--ro'}${busy ? ' wd-busy' : ''}`}
        role="slider"
        tabIndex={editable ? 0 : -1}
        aria-label={t('light.brightness')}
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
      {tunable && (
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
      )}
    </div>
  )
}

// ─── Single lights, sockets, scenes ───────────────────────────────────────────

function SwitchTile({ item, kind }: { item: EntityRef; kind: 'light' | 'switch' }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(item.entity)
  const busy = useBusy(item.entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  const pct = brightnessPct(state)
  const status = dead ? t('state.unavailable') : on ? (pct !== null ? `${pct} %` : t('state.on')) : t('state.off')
  return (
    <button
      type="button"
      className={`wd-lt wd-press wd-live${on ? ' wd-lt--on' : ''}${dead ? ' wd-lt--bad' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={on}
      disabled={dead || !canDo(item.entity, action)}
      onClick={() => runAction(item.entity, action)}
    >
      <Icon name={dead ? 'error' : item.icon ?? (kind === 'light' ? 'lightbulb' : 'outlet')} size={24} />
      <div className="wd-clip">
        <b className="wd-clip">{item.name ?? item.entity}</b>
        <span className="wd-num">{status}</span>
      </div>
    </button>
  )
}

function SceneButton({ scene, modeEntity }: { scene: SceneRef; modeEntity: string | undefined }) {
  // A scene has no "on" state; it is highlighted while the house mode it
  // belongs to (`mode:` in the configuration) is active.
  const mode = useEntity(modeEntity)
  const busy = useBusy(scene.entity)
  const active = !!modeEntity && isOn(mode)
  return (
    <button
      type="button"
      className={`wd-sc wd-press${active ? ' wd-sc--on' : ''}${busy ? ' wd-busy' : ''}`}
      disabled={!canDo(scene.entity, 'turn_on')}
      onClick={() => runAction(scene.entity, 'turn_on')}
    >
      <Icon name={scene.icon ?? 'light_mode'} size={22} />
      <span className="wd-clip">{scene.name ?? scene.entity}</span>
    </button>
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
  room, config, client, onClose,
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

  const modeEntity = (id: string | null | undefined) => config.header.modes.find((mode) => mode.id === id)?.entity
  // A room whose main "light" is a plain switch gets a button, not a dimmer.
  const dimmable = !!room.light && room.light.startsWith('light.')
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
  const hasMiddle = switchables.length > 0 || room.scenes.length > 0 || !!room.media || values.length > 0
  const columns = [dimmable ? '270px' : null, 'minmax(0, 1fr)', room.covers.length ? '280px' : null].filter(Boolean).join(' ')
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
          <button type="button" className="wd-iconbtn wd-iconbtn--ink wd-press wd-x" onClick={onClose} aria-label={t('common.close')}>
            <Icon name="close" size={24} />
          </button>
        </div>
        {dimmable && <BrightnessPanel entity={room.light!} />}
        <div className="wd-col">
          {switchables.length > 0 && (
            <div className="wd-lights">
              {switchables.slice(0, 6).map(({ item, kind }) => <SwitchTile key={item.entity} item={item} kind={kind} />)}
            </div>
          )}
          {room.scenes.length > 0 && (
            <div className="wd-scenes">
              {room.scenes.slice(0, 4).map((scene) => <SceneButton key={scene.entity} scene={scene} modeEntity={modeEntity(scene.mode)} />)}
            </div>
          )}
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
