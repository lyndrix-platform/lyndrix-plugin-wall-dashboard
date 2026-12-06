import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, EntityRef, NoticeItem, SceneRef } from '../lib/api'
import { api } from '../lib/api'
import { canDo, errorKey, runAction, showToast } from '../lib/actions'
import { isUnavailable, minutesSince } from '../lib/format'
import { closePanel, sceneRooms } from '../lib/house'
import { Icon } from '../lib/icons'
import { dropNotice, serverNow, useBusy, useEntity, useNotices, useTicking } from '../lib/store'
import { Lines, openNow } from './House'
import { Sheet } from './Sheet'

const COVER_BUTTONS: [string, string, string][] = [
  ['open_cover', 'expand_less', 'cover.do_open'],
  ['stop_cover', 'stop', 'cover.do_stop'],
  ['close_cover', 'expand_more', 'cover.do_close'],
]

// ─── Covers ──────────────────────────────────────────────────────────────────

function coverStatus(state: ReturnType<typeof useEntity>, t: (k: string, o?: Record<string, unknown>) => string) {
  if (isUnavailable(state)) return { text: t('state.unavailable'), closed: 0 }
  const position = typeof state!.a.current_position === 'number' ? state!.a.current_position : state!.s === 'closed' ? 0 : 100
  const closed = 100 - position
  const text = state!.s === 'opening' ? t('cover.opening')
    : state!.s === 'closing' ? t('cover.closing')
    : closed === 0 ? t('cover.open') : closed === 100 ? t('cover.closed') : t('cover.closed_pct', { pct: closed })
  return { text, closed }
}

function CoverCard({ cover, room }: { cover: EntityRef; room: string | null }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(cover.entity)
  const busy = useBusy(cover.entity)
  const dead = isUnavailable(state)
  const { text, closed } = coverStatus(state, t)
  const name = cover.name ?? cover.entity
  return (
    <div className={`wd-cv wd-live${dead ? ' wd-cv--bad' : ''}${busy ? ' wd-busy' : ''}`}>
      <div className="wd-cv__top">
        <div className="wd-shutter wd-shutter--mini" aria-hidden="true">
          <div className="wd-shutter__slats" style={{ transform: `scaleY(${closed / 100})` }} />
        </div>
        <div className="wd-clip">
          <b className="wd-clip">{name}</b>
          <span className="wd-num wd-clip">{room ? `${room} · ${text}` : text}</span>
        </div>
      </div>
      <div className="wd-cv__btns">
        {COVER_BUTTONS.map(([action, icon, label]) => (
          <button
            key={action} type="button" className="wd-press" aria-label={t(label, { name: room ? `${room} ${name}` : name })}
            disabled={dead || !canDo(cover.entity, action)} onClick={() => runAction(cover.entity, action)}
          >
            <Icon name={icon} size={22} />
          </button>
        ))}
      </div>
    </div>
  )
}

export function CoversPanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  const all = config.house.covers
  const seen = new Set<string>()
  const covers: { cover: EntityRef; room: string | null }[] = []
  for (const room of Object.values(config.rooms)) {
    for (const cover of room.covers) {
      if (seen.has(cover.entity)) continue
      seen.add(cover.entity)
      covers.push({ cover, room: room.name })
    }
  }
  const head = all ? (
    <div className="wd-sheet__acts" role="group" aria-label={t('cover.all')}>
      <span>{t('cover.all')}</span>
      {COVER_BUTTONS.map(([action, icon, label]) => (
        <button
          key={action} type="button" className="wd-chipbtn wd-press" aria-label={t(label, { name: t('cover.all') })}
          disabled={!canDo(all, action)} onClick={() => runAction(all, action)}
        >
          <Icon name={icon} size={20} />
        </button>
      ))}
    </div>
  ) : null
  return (
    <Sheet title={t('cover.title')} icon="blinds" scope="panel:covers" client={client} head={head} onClose={onClose}>
      {covers.length ? (
        <div className="wd-cvs">{covers.map(({ cover, room }) => <CoverCard key={cover.entity} cover={cover} room={room} />)}</div>
      ) : (
        <div className="wd-empty">{t('cover.none')}</div>
      )}
    </Sheet>
  )
}

// ─── Scenes ──────────────────────────────────────────────────────────────────

function SceneChip({ scene, active }: { scene: SceneRef; active: boolean }) {
  const busy = useBusy(scene.entity)
  return (
    <button
      type="button"
      className={`wd-sc wd-sc--row wd-press${active ? ' wd-sc--on' : ''}${busy ? ' wd-busy' : ''}`}
      aria-pressed={active}
      disabled={!canDo(scene.entity, 'turn_on')}
      onClick={() => runAction(scene.entity, 'turn_on')}
    >
      <Icon name={scene.icon ?? 'light_mode'} size={20} />
      <span className="wd-clip">{scene.name ?? scene.entity}</span>
    </button>
  )
}

export function ScenesPanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  // A scene has no state of its own: the one belonging to the current house
  // mode is highlighted.
  const mode = useEntity(config.header.system_mode?.entity)
  const current = isUnavailable(mode) ? null : mode!.s
  return (
    <Sheet title={t('scenes.title')} icon="auto_mode" client={client} onClose={onClose}>
      <div className="wd-scgroups">
        {sceneRooms(config).map((room) => (
          <section key={room.id} className="wd-scgroup">
            <h3 className="wd-card__h"><Icon name={room.icon} size={18} />{room.name}</h3>
            <div className="wd-scgrid">
              {room.scenes.map((scene) => (
                <SceneChip key={scene.entity} scene={scene} active={!!scene.mode && scene.mode === current} />
              ))}
            </div>
          </section>
        ))}
      </div>
    </Sheet>
  )
}

// ─── Media ───────────────────────────────────────────────────────────────────

const VOLUME_STEP = 0.05

function PlayerCard({ player }: { player: EntityRef }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(player.entity)
  const busy = useBusy(player.entity)
  const dead = isUnavailable(state)
  const off = state?.s === 'off' || state?.s === 'standby'
  const playing = state?.s === 'playing'
  const a = state?.a ?? {}
  const text = (key: string) => (typeof a[key] === 'string' ? (a[key] as string) : null)
  const line = dead ? t('state.unavailable')
    : off ? t('media.off')
    : [text('media_artist'), text('media_title')].filter(Boolean).join(' · ') || text('app_name') || t(playing ? 'media.playing' : 'media.idle')
  const volume = typeof a.volume_level === 'number' ? a.volume_level : null
  const name = player.name ?? player.entity
  const can = (action: string) => !dead && canDo(player.entity, action)
  const setVolume = (delta: number) =>
    volume !== null && runAction(player.entity, 'volume_set', { volume_level: Math.round(Math.min(1, Math.max(0, volume + delta)) * 100) / 100 })
  const transport: [string, string, string][] = [
    ['media_previous_track', 'skip_previous', 'media.previous'],
    [playing ? 'media_pause' : 'media_play', playing ? 'pause' : 'play_arrow', playing ? 'media.pause' : 'media.play'],
    ['media_next_track', 'skip_next', 'media.next'],
    ['media_stop', 'stop', 'media.stop'],
  ]
  return (
    <div className={`wd-pl wd-live${playing ? ' wd-pl--on' : ''}${dead || off ? ' wd-pl--off' : ''}${busy ? ' wd-busy' : ''}`}>
      <div className="wd-pl__top">
        <span className="wd-pl__ic"><Icon name={player.icon ?? (playing ? 'music_note' : 'speaker')} size={22} /></span>
        <div className="wd-clip">
          <b className="wd-clip">{name}</b>
          <span className="wd-clip">{line}</span>
        </div>
        {(can('turn_on') || can('turn_off')) && (
          <button
            type="button" className={`wd-mini wd-mini--box wd-press${off ? '' : ' wd-mini--on'}`}
            aria-label={t(off ? 'media.turn_on' : 'media.turn_off', { name })} aria-pressed={!off}
            disabled={!can(off ? 'turn_on' : 'turn_off')}
            onClick={() => runAction(player.entity, off ? 'turn_on' : 'turn_off')}
          >
            <Icon name="power" size={18} />
          </button>
        )}
      </div>
      <div className="wd-pl__ctl">
        {transport.map(([action, icon, label]) => (
          <button
            key={label} type="button" className="wd-press" aria-label={t(label)}
            disabled={off || !can(action)} onClick={() => runAction(player.entity, action)}
          >
            <Icon name={icon} size={20} />
          </button>
        ))}
        <span className="wd-pl__vol" role="group" aria-label={t('media.volume')}>
          <button type="button" className="wd-press" aria-label={t('media.quieter')} disabled={volume === null || !can('volume_set')} onClick={() => setVolume(-VOLUME_STEP)}>
            <Icon name="remove" size={18} />
          </button>
          <b className="wd-num">{volume === null ? '–' : `${Math.round(volume * 100)}`}</b>
          <button type="button" className="wd-press" aria-label={t('media.louder')} disabled={volume === null || !can('volume_set')} onClick={() => setVolume(VOLUME_STEP)}>
            <Icon name="add" size={18} />
          </button>
        </span>
      </div>
    </div>
  )
}

export function MediaPanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  return (
    <Sheet title={t('media.panel')} icon="music_note" scope="panel:media" client={client} onClose={onClose}>
      <div className="wd-pls">{config.media.players.map((player) => <PlayerCard key={player.entity} player={player} />)}</div>
    </Sheet>
  )
}

// ─── Guests ──────────────────────────────────────────────────────────────────

function QrCard({ entity, title, icon }: { entity: string; title: string; icon: string }) {
  const { t } = useTranslation('wall_dashboard')
  const [url, setUrl] = React.useState<string | null>(null)
  const [failed, setFailed] = React.useState(false)
  React.useEffect(() => {
    let alive = true
    let made: string | null = null
    api.picture(entity).then(
      (objectUrl) => {
        made = objectUrl
        if (alive) setUrl(objectUrl)
        else URL.revokeObjectURL(objectUrl)
      },
      () => alive && setFailed(true),
    )
    return () => {
      alive = false
      if (made) URL.revokeObjectURL(made)
    }
  }, [entity])
  return (
    <figure className="wd-qr">
      <div className="wd-qr__img">
        {url ? <img src={url} alt={t('guests.qr_alt', { name: title })} /> : (
          <span className="wd-quiet">{t(failed ? 'guests.failed' : 'common.loading')}</span>
        )}
      </div>
      <figcaption><Icon name={icon} size={18} />{title}</figcaption>
    </figure>
  )
}

export function GuestsPanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  const guests = config.guests!
  return (
    <Sheet title={t('guests.title')} icon="groups" size="mid" client={client} onClose={onClose}>
      <div className="wd-qrs">
        {guests.wifi && <QrCard entity={guests.wifi} title={t('guests.wifi')} icon="wifi" />}
        {guests.pairdrop && <QrCard entity={guests.pairdrop} title={t('guests.pairdrop')} icon="share" />}
      </div>
      <p className="wd-sub wd-qrs__note">{guests.text ?? t('guests.hint')}</p>
    </Sheet>
  )
}

// ─── Everybody out ───────────────────────────────────────────────────────────

export function AwayDialog({ config }: { config: DashboardConfig }) {
  const { t } = useTranslation('wall_dashboard')
  const away = config.away!
  // Read once when the dialog opens: a list that changes under the finger is worse.
  const [open] = React.useState(() => (away.check_openings ? openNow(config) : []))
  const [running, setRunning] = React.useState(false)
  const go = () => {
    setRunning(true)
    api.away().then(
      (result) => {
        closePanel()
        if (result.ok) showToast('away.done', undefined, 'ok')
        else showToast('away.partly', { count: result.steps.filter((step) => !step.ok).length })
      },
      (err) => {
        setRunning(false)
        showToast(errorKey(err))
      },
    )
  }
  return (
    <>
      <div className="wd-scrim" onClick={closePanel} />
      <div className="wd-dialog wd-dialog--away" role="alertdialog" aria-modal="true" aria-labelledby="wd-away-title">
        <h3 id="wd-away-title">{t('away.title')}</h3>
        {open.length > 0 && (
          <div className="wd-warnbox" role="status">
            <Icon name="warning" size={20} />
            <span>{t('away.open', { names: open.join(', '), count: open.length })}</span>
          </div>
        )}
        <p>{t('away.body')}</p>
        <ul className="wd-steps">
          {away.steps.map((step) => <li key={`${step.entity}-${step.action}`}>{step.name ?? `${step.entity} · ${step.action}`}</li>)}
        </ul>
        <div className="wd-dialog__row">
          <button type="button" className="wd-btn wd-press" onClick={closePanel}>{t('confirm.no')}</button>
          <button type="button" className="wd-btn wd-btn--primary wd-press" autoFocus disabled={running} onClick={go}>
            {t(running ? 'away.running' : 'away.go')}
          </button>
        </div>
      </div>
    </>
  )
}

// ─── Notices ─────────────────────────────────────────────────────────────────

export const NOTICE_TONE: Record<NoticeItem['level'], string> = { info: '', ok: 'ok', warn: 'warn', alert: 'down' }

function NoticeRow({ notice }: { notice: NoticeItem }) {
  const { t } = useTranslation('wall_dashboard')
  const minutes = useTicking(() => minutesSince(notice.created_at, serverNow()) ?? 0)
  const age = minutes < 1 ? t('sensor.just_now') : minutes < 90 ? t('sensor.minutes_ago', { count: minutes }) : t('sensor.hours_ago', { count: Math.round(minutes / 60) })
  const dismiss = () => {
    dropNotice(notice.id)
    api.dismissNotice(notice.id).catch((err) => showToast(errorKey(err)))
  }
  const tone = NOTICE_TONE[notice.level]
  return (
    <div className={`wd-hrow${tone ? ` wd-hrow--${tone}` : ''}`}>
      <Icon name={notice.icon} size={22} />
      <Lines title={notice.text} value={age} />
      <button type="button" className="wd-mini wd-press" aria-label={t('notices.dismiss', { text: notice.text })} onClick={dismiss}>
        <Icon name="close" size={18} />
      </button>
    </div>
  )
}

export function NoticesPanel({ client, onClose }: { client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  const notices = useNotices()
  React.useEffect(() => {
    if (!notices.length) onClose()
  }, [notices.length, onClose])
  return (
    <Sheet title={t('notices.title')} icon="notifications" size="mid" client={client} onClose={onClose}>
      <div className="wd-sec">{notices.map((notice) => <NoticeRow key={notice.id} notice={notice} />)}</div>
    </Sheet>
  )
}
