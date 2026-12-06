import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, EntityRef, RoomConfig } from '../lib/api'
import { canDo, isReadonly, runAction } from '../lib/actions'
import { brightnessPct, isOn, isUnavailable, num } from '../lib/format'
import { type PanelName, openPanel, sceneRooms } from '../lib/house'
import { Icon } from '../lib/icons'
import { useBusy, useEntity } from '../lib/store'
import { SmokeBadge } from './House'

/** "21,4° · 46 %" from a room's temperature and humidity sensors. */
function Climate({ temperature, humidity }: { temperature?: string; humidity?: string }) {
  const { i18n } = useTranslation('wall_dashboard')
  const temp = useEntity(temperature)
  const hum = useEntity(humidity)
  const parts: string[] = []
  const t1 = isUnavailable(temp) ? null : num(temp!.s, i18n.language, 1)
  const h1 = isUnavailable(hum) ? null : num(hum!.s, i18n.language)
  if (t1 !== null) parts.push(`${t1}°`)
  if (h1 !== null) parts.push(`${h1} %`)
  return parts.length ? <span className="wd-num wd-live">{parts.join(' · ')}</span> : null
}

function PresenceDot({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  return isOn(state) ? <span className="wd-pres wd-live" role="img" aria-label={t('tile.presence')} /> : null
}

/** The light automation is off: the light stays as it was set. */
function ManualHint({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  if (isUnavailable(state) || isOn(state)) return null
  return <span className="wd-manual wd-live"><Icon name="lightbulb" size={14} />{t('auto.manual_short')}</span>
}

function RoomTile({ room, onOpen }: { room: RoomConfig; onOpen: (id: string) => void }) {
  const { t } = useTranslation('wall_dashboard')
  const light = useEntity(room.light)
  const busy = useBusy(room.light)
  const dead = !!room.light && isUnavailable(light)
  const on = isOn(light)
  const pct = brightnessPct(light)
  const locked = room.readonly || room.confirm

  let status: string
  if (!room.light) status = t('tile.no_light')
  else if (dead) status = t('state.unavailable')
  else if (on) status = pct !== null ? t('tile.on_pct', { pct }) : t('state.on')
  else status = t('state.off')

  const action = on ? 'turn_off' : 'turn_on'
  const switchable = !!room.light && !dead && canDo(room.light, action)
  const cls = `wd-tile${on ? ' wd-tile--lit' : ''}${dead ? ' wd-tile--bad' : ''}${locked ? ' wd-tile--lock' : ''}`
  return (
    <div className={cls}>
      <button type="button" className="wd-tile__open" onClick={() => onOpen(room.id)} aria-label={t('tile.open', { name: room.name })} />
      <button
        type="button"
        className={`wd-tile__ic wd-press wd-live${busy ? ' wd-busy' : ''}`}
        disabled={!switchable}
        aria-pressed={room.light ? on : undefined}
        aria-label={t(on ? 'tile.switch_off' : 'tile.switch_on', { name: room.name })}
        onClick={() => room.light && runAction(room.light, action)}
      >
        <Icon name={dead ? 'error' : room.icon} size={24} />
      </button>
      <h3 className="wd-tile__name wd-clip">{room.name}</h3>
      <div className="wd-tile__st wd-clip wd-num wd-live">{status}</div>
      {room.presence && <PresenceDot entity={room.presence} />}
      <div className="wd-tile__ft">
        {locked && <Icon name="lock" size={15} />}
        {room.readonly ? <span>{t('tile.readonly')}</span> : room.confirm ? <span>{t('tile.confirm')}</span> : null}
        {room.auto_light && <ManualHint entity={room.auto_light} />}
        <Climate temperature={room.temperature} humidity={room.humidity} />
      </div>
    </div>
  )
}

function GroupChip({ group }: { group: EntityRef }) {
  const state = useEntity(group.entity)
  const busy = useBusy(group.entity)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  return (
    <button
      type="button"
      className={`wd-chipbtn wd-press wd-live${on ? ' wd-chipbtn--on' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={on}
      disabled={isUnavailable(state) || !canDo(group.entity, action)}
      onClick={() => runAction(group.entity, action)}
    >
      <span className="wd-clip">{group.name ?? group.entity}</span>
    </button>
  )
}

function AllLightsTile({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const entity = config.house.lights!
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const on = isOn(state)
  const action = on ? 'turn_off' : 'turn_on'
  return (
    <div className={`wd-tile${on ? ' wd-tile--lit' : ''}${dead ? ' wd-tile--bad' : ''}`}>
      <button
        type="button"
        className={`wd-tile__ic wd-press wd-live${busy ? ' wd-busy' : ''}`}
        disabled={dead || !canDo(entity, action)}
        aria-pressed={on}
        aria-label={t(on ? 'tile.all_off' : 'tile.all_on')}
        onClick={() => runAction(entity, action)}
      >
        <Icon name={dead ? 'error' : 'home'} size={24} />
      </button>
      <h3 className="wd-tile__name wd-clip">{t('tile.all_lights')}</h3>
      <div className="wd-tile__st wd-tile__st--row wd-live">
        <span className="wd-clip">{t(dead ? 'state.unavailable' : on ? 'tile.some_on' : 'tile.all_dark')}</span>
        <SmokeBadge config={config} />
      </div>
      {config.house.light_groups.length > 0 && (
        <div className="wd-tile__actions">
          {config.house.light_groups.map((group) => <GroupChip key={group.entity} group={group} />)}
        </div>
      )}
    </div>
  )
}

function CoversTile({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const busy = useBusy(entity)
  const dead = isUnavailable(state)
  const position = typeof state?.a.current_position === 'number' ? state.a.current_position : null
  let status: string
  if (dead) status = t('state.unavailable')
  else if (state!.s === 'opening') status = t('cover.opening')
  else if (state!.s === 'closing') status = t('cover.closing')
  else if (position !== null && position > 0 && position < 100) status = t('cover.closed_pct', { pct: 100 - position })
  else status = t(state!.s === 'closed' ? 'cover.closed' : 'cover.open')
  const buttons: [string, string, string][] = [
    ['open_cover', 'expand_less', 'cover.do_open'],
    ['stop_cover', 'stop', 'cover.do_stop'],
    ['close_cover', 'expand_more', 'cover.do_close'],
  ]
  return (
    <div className={`wd-tile${dead ? ' wd-tile--bad' : ''}`}>
      <button type="button" className="wd-tile__open" onClick={() => openPanel('covers')} aria-label={t('cover.show_all')} />
      <div className={`wd-tile__ic wd-live${busy ? ' wd-busy' : ''}`}>
        <Icon name={dead ? 'error' : 'blinds'} size={24} />
      </div>
      <h3 className="wd-tile__name wd-clip">{t('tile.covers')}</h3>
      <div className="wd-tile__st wd-clip wd-num wd-live">{status}</div>
      <div className="wd-tile__actions">
        {buttons.map(([action, icon, label]) => (
          <button
            key={action}
            type="button"
            className="wd-chipbtn wd-press"
            disabled={dead || !canDo(entity, action)}
            aria-label={t(label, { name: t('tile.covers') })}
            onClick={() => runAction(entity, action)}
          >
            <Icon name={icon} size={20} />
          </button>
        ))}
      </div>
      {isReadonly(entity) && <span className="wd-sr">{t('tile.readonly')}</span>}
    </div>
  )
}

/** Scenes, media, guests, away — whatever is configured, as a 2 × 2 grid. */
function QuickTile({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const items: [PanelName, string, string][] = []
  if (sceneRooms(config).length) items.push(['scenes', 'auto_mode', 'scenes.title'])
  if (config.media.players.length) items.push(['media', 'music_note', 'media.panel'])
  if (config.guests) items.push(['guests', 'qr_code', 'guests.title'])
  if (config.away) items.push(['away', 'logout', 'away.button'])
  return (
    <div className={`wd-tile wd-quick wd-quick--${items.length}`}>
      {items.map(([panel, icon, label]) => (
        <button
          key={panel} type="button"
          className={`wd-quick__b wd-press${panel === 'away' ? ' wd-quick__b--away' : ''}`}
          onClick={() => openPanel(panel)}
        >
          <Icon name={icon} size={22} />
          <span className="wd-clip">{t(label)}</span>
        </button>
      ))}
    </div>
  )
}

export const Tiles = React.memo(function Tiles({
  config, onOpen,
}: {
  config: DashboardConfig
  onOpen: (roomId: string) => void
}) {
  return (
    <section className="wd-rooms">
      {config.tiles.map((id) => {
        if (id === 'all_lights') return config.house.lights ? <AllLightsTile key={id} config={config} /> : null
        if (id === 'covers') return config.house.covers ? <CoversTile key={id} entity={config.house.covers} /> : null
        if (id === 'quick') return <QuickTile key={id} config={config} />
        const room = config.rooms[id]
        return room ? <RoomTile key={id} room={room} onOpen={onOpen} /> : null
      })}
    </section>
  )
})
