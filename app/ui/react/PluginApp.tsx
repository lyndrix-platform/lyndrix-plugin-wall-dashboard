import React from 'react'
// Provided by the host shell (window.__lyndrix_react_i18next); strings come
// from locales/wall_dashboard.<locale>.json (namespace "wall_dashboard").
import { useTranslation } from 'react-i18next'
import { AdminPanel } from './components/Admin'
import { Header } from './components/Header'
import { HousePanel, SmokeAlarm, useFireActive } from './components/House'
import { AwayDialog, CoversPanel, GuestsPanel, MediaPanel, NoticesPanel, ScenesPanel } from './components/Panels'
import { Night } from './components/Night'
import { RoomPopup } from './components/RoomPopup'
import { Setup } from './components/Setup'
import { Aura } from './components/Aura'
import { Side } from './components/Side'
import { Strip } from './components/Strip'
import { Tiles } from './components/Tiles'
import type { DashboardConfig } from './lib/api'
import { ApiError, api } from './lib/api'
import { answerConfirm, setActionConfig, useUi } from './lib/actions'
import { inTimeWindow, isOn } from './lib/format'
import { closePanel, usePanel } from './lib/house'
import { dimScreen, onMotion, restoreScreen } from './lib/fully'
import { Icon } from './lib/icons'
import { startJarvis } from './lib/jarvis'
import { Stream, useConfigVersion, useEntity, useLink, useTicking } from './lib/store'
import css from './wall.css?inline'

const STYLE_ID = 'wd-style'
const REF_W = 1280
const REF_H = 800
// Below this width the fixed stage would be unreadably small: stack and scroll.
const COMPACT_BELOW = 760
const CLIENT_KEY = 'wall_dashboard_client'
const CLIENT_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/

function useStyle() {
  React.useLayoutEffect(() => {
    if (document.getElementById(STYLE_ID)) return
    const style = document.createElement('style')
    style.id = STYLE_ID
    style.textContent = css
    document.head.appendChild(style)
  }, [])
}

const query = () => new URLSearchParams(window.location.search)

/** `?client=tablet-kitchen` names this tablet; remembered so a reload without it still knows. */
function readClient(): string | null {
  const fromUrl = query().get('client')
  if (fromUrl && CLIENT_PATTERN.test(fromUrl)) {
    localStorage.setItem(CLIENT_KEY, fromUrl)
    return fromUrl
  }
  const stored = localStorage.getItem(CLIENT_KEY)
  return stored && CLIENT_PATTERN.test(stored) ? stored : null
}

interface Stage { width: number; height: number; scale: number; compact: boolean; hostHeight: number }

/**
 * The dashboard is drawn on a fixed 1280 × 800 stage and scaled to the space
 * it gets, so a tile is the same share of the screen on every tablet. Extra
 * room in one direction (a 16:9 screen, a visible status bar) widens the
 * stage instead of leaving bars.
 */
function useStage(host: React.RefObject<HTMLDivElement>, full: boolean): Stage {
  const [stage, setStage] = React.useState<Stage>({ width: REF_W, height: REF_H, scale: 1, compact: false, hostHeight: REF_H })
  React.useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    const measure = () => {
      const rect = element.getBoundingClientRect()
      const width = rect.width
      const hostHeight = full ? window.innerHeight : Math.max(420, window.innerHeight - rect.top - 16)
      if (width < COMPACT_BELOW) {
        setStage({ width, height: hostHeight, scale: 1, compact: true, hostHeight })
        return
      }
      const scale = Math.min(width / REF_W, hostHeight / REF_H)
      setStage({ width: width / scale, height: hostHeight / scale, scale, compact: false, hostHeight })
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    window.addEventListener('resize', measure)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [host, full])
  return stage
}

type Load =
  | { phase: 'loading' }
  | { phase: 'ready'; config: DashboardConfig }
  | { phase: 'unconfigured' }
  | { phase: 'forbidden' }
  | { phase: 'error' }

function useConfig(client: string | null): [Load, () => void] {
  const [load, setLoad] = React.useState<Load>({ phase: 'loading' })
  const [attempt, setAttempt] = React.useState(0)
  const version = useConfigVersion()
  const reload = React.useCallback(() => setAttempt((n) => n + 1), [])
  React.useEffect(() => {
    let alive = true
    let retry: number | undefined
    api.config(client).then(
      (config) => alive && setLoad({ phase: 'ready', config }),
      (err) => {
        if (!alive) return
        if (err instanceof ApiError && err.status === 409) setLoad({ phase: 'unconfigured' })
        else if (err instanceof ApiError && err.status === 403) setLoad({ phase: 'forbidden' })
        else if (err instanceof ApiError && err.status === 401) setLoad({ phase: 'loading' })
        else {
          // Core restarting or the network is away: keep what is on screen and try again.
          setLoad((old) => (old.phase === 'ready' ? old : { phase: 'error' }))
          retry = window.setTimeout(() => setAttempt((n) => n + 1), 5000)
        }
      },
    )
    return () => {
      alive = false
      window.clearTimeout(retry)
    }
  }, [client, attempt, version])
  return [load, reload]
}

/** Night screen: the configured helper is on, or the local time is inside the window. */
function useNight(config: DashboardConfig): boolean {
  const mode = useEntity(config.night.mode_entity)
  const house = useEntity(config.night.system_modes?.length ? config.header.system_mode?.entity : null)
  const inWindow = useTicking(() => inTimeWindow(config.night.start, config.night.end, new Date()))
  return isOn(mode) || (!!house && !!config.night.system_modes?.includes(house.s)) || inWindow
}

function Dialogs() {
  const { t } = useTranslation('wall_dashboard')
  const { toast, confirm } = useUi()
  return (
    <>
      {confirm && (
        <>
          <div className="wd-scrim" onClick={() => answerConfirm(false)} />
          <div className="wd-dialog" role="alertdialog" aria-modal="true" aria-labelledby="wd-confirm-title">
            <h3 id="wd-confirm-title">{t('confirm.title', { room: confirm.room || t('confirm.this_room') })}</h3>
            <p>{t('confirm.body')}</p>
            <div className="wd-dialog__row">
              <button type="button" className="wd-btn wd-press" onClick={() => answerConfirm(false)}>{t('confirm.no')}</button>
              <button type="button" className="wd-btn wd-btn--primary wd-press" autoFocus onClick={() => answerConfirm(true)}>{t('confirm.yes')}</button>
            </div>
          </div>
        </>
      )}
      {toast && (
        <div className={`wd-toast${toast.tone === 'ok' ? ' wd-toast--ok' : ''}`} role={toast.tone === 'ok' ? 'status' : 'alert'}>
          <Icon name={toast.tone === 'ok' ? 'check_circle' : 'error'} size={20} />
          {t(toast.key, toast.params)}
        </div>
      )}
    </>
  )
}

function Dashboard({
  config, client, kiosk, full, compact, onToggleFull, onSetup,
}: {
  config: DashboardConfig
  client: string | null
  kiosk: boolean
  full: boolean
  compact: boolean
  onToggleFull: () => void
  onSetup: (() => void) | null
}) {
  const [roomId, setRoomId] = React.useState<string | null>(null)
  const [awakeUntil, setAwakeUntil] = React.useState(0)
  const panel = usePanel()
  const link = useLink()
  const night = useNight(config)
  const fire = useFireActive(config)
  const awake = useTicking(() => Date.now() < awakeUntil)
  // Smoke wakes the screen: the alarm is never drawn on a dimmed night view.
  const showNight = night && !awake && roomId === null && panel === null && !fire
  const wakeMs = config.night.wake_seconds * 1000

  const wake = React.useCallback(() => setAwakeUntil(Date.now() + wakeMs), [wakeMs])
  // While it is night, every touch keeps the dashboard awake a little longer,
  // and Fully's motion detection wakes it without a touch.
  React.useEffect(() => {
    if (!night) return
    const unbind = onMotion(wake)
    window.addEventListener('pointerdown', wake, true)
    return () => {
      unbind()
      window.removeEventListener('pointerdown', wake, true)
    }
  }, [night, wake])
  React.useEffect(() => {
    if (!showNight) return
    dimScreen(config.night.brightness)
    return restoreScreen
  }, [showNight, config.night.brightness])

  // While a room is open the page behind it takes no focus and no taps.
  const main = React.useRef<HTMLElement>(null)
  React.useEffect(() => {
    if (main.current) main.current.inert = roomId !== null || panel !== null
  }, [roomId, panel])
  // A popup left open does not come back the next time the dashboard mounts.
  React.useEffect(() => closePanel, [])

  const openRoom = React.useCallback((id: string) => setRoomId(id), [])
  const closeRoom = React.useCallback(() => setRoomId(null), [])
  const room = roomId ? config.rooms[roomId] : undefined
  const stale = link.connection !== 'open' || link.ha?.connected === false

  if (showNight) return <Night config={config} onWake={wake} />
  const sheet = { config, client, onClose: closePanel }
  return (
    <>
      <Aura config={config} />
      <Header config={config} full={full} kiosk={kiosk} onToggleFull={onToggleFull} onSetup={compact ? null : onSetup} />
      <main ref={main} className={`wd-main${stale ? ' wd-stale' : ''}`}>
        <div className="wd-left">
          <Tiles config={config} onOpen={openRoom} />
          <Strip config={config} />
        </div>
        <Side config={config} client={client} />
      </main>
      {room && <RoomPopup room={room} config={config} client={client} onClose={closeRoom} />}
      {panel === 'house' && <HousePanel {...sheet} />}
      {panel === 'admin' && <AdminPanel {...sheet} />}
      {panel === 'covers' && <CoversPanel {...sheet} />}
      {panel === 'scenes' && <ScenesPanel {...sheet} />}
      {panel === 'media' && <MediaPanel {...sheet} />}
      {panel === 'guests' && config.guests && <GuestsPanel {...sheet} />}
      {panel === 'notices' && <NoticesPanel client={client} onClose={closePanel} />}
      {panel === 'away' && config.away && <AwayDialog config={config} />}
      <SmokeAlarm config={config} />
    </>
  )
}

export default function PluginApp() {
  useStyle()
  const { t } = useTranslation('wall_dashboard')
  const host = React.useRef<HTMLDivElement>(null)
  const kiosk = React.useMemo(() => query().get('kiosk') === '1', [])
  const client = React.useMemo(readClient, [])
  const [full, setFull] = React.useState(kiosk)
  const [setup, setSetup] = React.useState(false)
  const [canManage, setCanManage] = React.useState(false)
  const stage = useStage(host, full)
  const [load, reload] = useConfig(client)
  const config = load.phase === 'ready' ? load.config : null

  React.useEffect(() => {
    setActionConfig(config)
  }, [config])

  // One stream for the home screen, for as long as the dashboard is mounted.
  const configured = config !== null
  React.useEffect(() => {
    if (!configured) return
    const stream = new Stream(null, client)
    stream.start()
    return () => stream.stop()
  }, [configured, client])

  // Jarvis lives as long as the dashboard, not the card: it keeps listening
  // behind the night view and the room popup.
  React.useEffect(() => {
    if (!configured) return
    return startJarvis(client)
  }, [configured, client])

  // The gear is for accounts that may edit the configuration. A tablet in
  // kiosk mode never shows it, so it does not ask either.
  React.useEffect(() => {
    if (kiosk) return
    let alive = true
    api.rawConfig().then(
      () => alive && setCanManage(true),
      (err) => alive && setCanManage(err instanceof ApiError && err.status === 404),
    )
    return () => {
      alive = false
    }
  }, [kiosk])

  React.useEffect(() => {
    if (!full || kiosk) return
    const onKey = (event: KeyboardEvent) => event.key === 'Escape' && !event.defaultPrevented && setFull(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [full, kiosk])

  const closeSetup = () => {
    setSetup(false)
    reload()
  }

  let body: React.ReactNode
  if (setup || load.phase === 'unconfigured') {
    body = <Setup onDone={closeSetup} canClose={load.phase === 'ready'} />
  } else if (config) {
    body = (
      <Dashboard
        config={config} client={client} kiosk={kiosk} full={full} compact={stage.compact}
        onToggleFull={() => setFull((value) => !value)} onSetup={canManage ? () => setSetup(true) : null}
      />
    )
  } else {
    body = (
      <div className="wd-center">
        {load.phase === 'forbidden' ? (
          <div className="wd-setup"><h2>{t('forbidden.title')}</h2><p>{t('forbidden.body')}</p></div>
        ) : (
          <div className="wd-quiet" role="status" style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
            <Icon name="progress" size={22} className="wd-spin" />
            {t(load.phase === 'error' ? 'common.retrying' : 'common.loading')}
          </div>
        )}
      </div>
    )
  }

  const rootStyle: React.CSSProperties = stage.compact
    ? {}
    : { width: stage.width, height: stage.height, transform: `scale(${stage.scale})`, transformOrigin: '0 0' }
  return (
    <div ref={host} className={`wd-host${full ? ' wd-host--full' : ''}`} style={{ height: stage.hostHeight }}>
      <div className={`wd-root${stage.compact ? ' wd-root--compact' : ''}`} style={rootStyle}>
        {body}
        <Dialogs />
      </div>
    </div>
  )
}
