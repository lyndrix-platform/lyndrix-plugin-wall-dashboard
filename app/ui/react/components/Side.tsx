import React from 'react'
import { CalendarCard } from './Calendar'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig, TimerItem } from '../lib/api'
import { api } from '../lib/api'
import { errorKey, showToast } from '../lib/actions'
import { countdownText } from '../lib/format'
import { Icon } from '../lib/icons'
import { reconnectJarvis, setJarvisMuted, useJarvis } from '../lib/jarvis'
import { usePolled } from '../lib/polling'
import { serverNow, setTimers, useTicking, useTimers } from '../lib/store'

const TASKS_REFRESH_MS = 5 * 60 * 1000
const PRESET_MINUTES = [5, 10, 15, 30]
const MAX_CUSTOM_MINUTES = 24 * 60

/** Steps of the custom timer: fine at first, coarser for long ones. */
function stepMinutes(value: number, up: boolean): number {
  const at = up ? value : value - 1
  const step = at < 10 ? 1 : at < 60 ? 5 : at < 180 ? 15 : 60
  return Math.min(MAX_CUSTOM_MINUTES, Math.max(1, value + (up ? step : -step)))
}
const MAX_TIMERS_SHOWN = 3
const MAX_TASKS_SHOWN = 6
// The server lists a finished timer for ten minutes; the tablet drops it on
// its own after that, without waiting for the next timer event.
const DONE_VISIBLE_MS = 10 * 60 * 1000

// The last exchange stays readable for a while, then the card goes quiet again.
const TURN_VISIBLE_MS = 10 * 60 * 1000
// Errors the client does not retry on its own get a button.
const MANUAL = new Set(['superseded', 'proto', 'mic_denied', 'mic_failed', 'auth'])
const LIVE: Record<string, string> = {
  idle: 'mic', listening: 'mic', followup: 'mic', recording: 'mic', thinking: 'progress', speaking: 'speaker', muted: 'mic_off',
}

function JarvisCard() {
  const { t } = useTranslation('wall_dashboard')
  const view = useJarvis()
  const turnFresh = useTicking(() => !!view.turn && Date.now() - view.turn.at < TURN_VISIBLE_MS)
  const online = view.phase in LIVE
  // The server rests in `listening` (waiting for the wake word); right after an
  // answer it keeps listening for a follow-up without one.
  const phase = view.muted && online ? 'muted' : view.followup && view.phase === 'listening' ? 'followup' : view.phase

  if (!online) {
    const error = view.phase === 'error'
    const title = error
      ? t('jarvis.error')
      : view.phase === 'connecting' && !view.reason ? t('jarvis.state.connecting') : t('jarvis.offline')
    const hint = view.detail
      ?? (view.reason ? t(`jarvis.reason.${view.reason}`, { defaultValue: t('jarvis.offline_hint') }) : t('jarvis.offline_hint'))
    return (
      <div className={`wd-card wd-jv wd-jv--off${error ? ' wd-jv--err' : ''}`}>
        <div className="wd-jvtop">
          <div className="wd-orb"><Icon name={error ? 'error' : 'mic_off'} size={22} /></div>
          <div className="wd-grow">
            <b>{title}</b>
            <span className="wd-live">{hint}</span>
          </div>
          {error && view.reason && MANUAL.has(view.reason) && (
            <button type="button" className="wd-segbtn wd-press" onClick={reconnectJarvis}>{t('jarvis.reconnect')}</button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className={`wd-card wd-jv wd-jv--${phase}`}>
      <div className="wd-jvtop">
        <div className={`wd-orb wd-orb--${phase}`}>
          <Icon name={LIVE[phase]} size={22} className={phase === 'thinking' ? 'wd-spin' : undefined} />
        </div>
        <div className="wd-grow">
          <b>{t('jarvis.title')}</b>
          <span className="wd-live" role="status">{t(`jarvis.state.${phase}`)}</span>
        </div>
        <button
          type="button"
          className={`wd-iconbtn wd-press${view.muted ? ' wd-iconbtn--warn' : ''}`}
          aria-pressed={view.muted}
          aria-label={t(view.muted ? 'jarvis.unmute' : 'jarvis.mute')}
          onClick={() => setJarvisMuted(!view.muted)}
        >
          <Icon name={view.muted ? 'mic_off' : 'mic'} size={20} />
        </button>
      </div>
      {view.needsTap && <div className="wd-jvnote">{t('jarvis.tap_audio')}</div>}
      {turnFresh && view.turn && (
        <div className="wd-jvturn">
          {view.turn.question && <q className="wd-jvq wd-clip">{view.turn.question}</q>}
          {view.turn.answer && <p className="wd-jva">{view.turn.answer}</p>}
        </div>
      )}
    </div>
  )
}

const RING = 2 * Math.PI * 12

function TimerRow({ timer }: { timer: TimerItem }) {
  const { t } = useTranslation('wall_dashboard')
  // Remaining whole seconds: the row re-renders once a second while it runs
  // and not at all once it is done.
  const remaining = useTicking(() => {
    const ms = timer.ends_at * 1000 - serverNow()
    return ms < -DONE_VISIBLE_MS ? -1 : Math.max(0, Math.ceil(ms / 1000))
  })
  if (remaining < 0) return null
  const done = remaining === 0
  const fraction = done ? 1 : 1 - remaining / Math.max(1, timer.duration_seconds)
  const cancel = () => {
    api.deleteTimer(timer.id).catch((err) => showToast(errorKey(err)))
  }
  return (
    <div className={`wd-timer${done ? ' wd-timer--done' : ''}`}>
      <svg className="wd-ring" viewBox="0 0 30 30" aria-hidden="true">
        <circle cx="15" cy="15" r="12" fill="none" stroke="var(--wd-soft)" strokeWidth="3" />
        <circle
          cx="15" cy="15" r="12" fill="none" strokeWidth="3" strokeLinecap="round"
          stroke={done ? 'var(--wd-ok)' : 'var(--wd-warn)'}
          strokeDasharray={RING} strokeDashoffset={RING * (1 - fraction)} transform="rotate(-90 15 15)"
        />
      </svg>
      <div className="wd-timer__n wd-clip">{timer.label}</div>
      <div className="wd-timer__v wd-num" role="timer">{done ? t('timers.done') : countdownText(remaining * 1000)}</div>
      <button type="button" className="wd-mini wd-press" onClick={cancel} aria-label={t(done ? 'timers.dismiss' : 'timers.cancel', { name: timer.label })}>
        <Icon name="close" size={18} />
      </button>
    </div>
  )
}

function durationText(minutes: number, t: (key: string, options?: Record<string, unknown>) => string): string {
  if (minutes < 60) return t('timers.preset', { minutes })
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? t('timers.hours_minutes', { hours, minutes: rest }) : t('timers.hours', { hours })
}

function TimersCard({ client, room }: { client: string | null; room: string | null }) {
  const { t } = useTranslation('wall_dashboard')
  const timers = useTimers()
  const [starting, setStarting] = React.useState(false)
  // Own duration: null = the presets show, a number = the stepper shows.
  const [custom, setCustom] = React.useState<number | null>(null)
  const start = (minutes: number) => {
    setStarting(true)
    setCustom(null)
    api
      .createTimer(
        minutes < 60 ? t('timers.preset_label', { minutes }) : durationText(minutes, t),
        minutes * 60,
        client,
        room,
      )
      // The stream delivers the new list too; this only makes the tap feel instant.
      .then(({ timer }) => setTimers([...timers.filter((item) => item.id !== timer.id), timer].sort((a, b) => a.ends_at - b.ends_at)))
      .catch((err) => showToast(errorKey(err)))
      .finally(() => setStarting(false))
  }
  const shown = timers.slice(0, MAX_TIMERS_SHOWN)
  return (
    <div className="wd-card">
      <h3 className="wd-card__h">
        <Icon name="timer" size={18} />{t('timers.title')}
        {timers.length > shown.length && <span className="wd-grow" />}
        {timers.length > shown.length && <span className="wd-num">{t('timers.more', { count: timers.length - shown.length })}</span>}
      </h3>
      {shown.map((timer) => <TimerRow key={timer.id} timer={timer} />)}
      {shown.length === 0 && <div className="wd-quiet">{t('timers.empty')}</div>}
      {custom === null ? (
        <div className="wd-presets wd-presets--5" role="group" aria-label={t('timers.start')}>
          {PRESET_MINUTES.map((minutes) => (
            <button key={minutes} type="button" className="wd-preset wd-press wd-num" disabled={starting} onClick={() => start(minutes)}>
              {t('timers.preset', { minutes })}
            </button>
          ))}
          <button type="button" className="wd-preset wd-press" disabled={starting} aria-label={t('timers.custom')} onClick={() => setCustom(20)}>
            <Icon name="add" size={18} />
          </button>
        </div>
      ) : (
        <div className="wd-presets wd-stepper" role="group" aria-label={t('timers.custom')}>
          <button type="button" className="wd-preset wd-press" aria-label={t('timers.less')} disabled={custom <= 1} onClick={() => setCustom(stepMinutes(custom, false))}>
            <Icon name="remove" size={18} />
          </button>
          <output className="wd-stepper__v wd-num" aria-live="polite">{durationText(custom, t)}</output>
          <button type="button" className="wd-preset wd-press" aria-label={t('timers.more_time')} disabled={custom >= MAX_CUSTOM_MINUTES} onClick={() => setCustom(stepMinutes(custom, true))}>
            <Icon name="add" size={18} />
          </button>
          <button type="button" className="wd-preset wd-preset--go wd-press" disabled={starting} onClick={() => start(custom)}>
            {t('timers.go')}
          </button>
          <button type="button" className="wd-preset wd-press" aria-label={t('common.close')} onClick={() => setCustom(null)}>
            <Icon name="close" size={18} />
          </button>
        </div>
      )}
    </div>
  )
}

function TasksCard({ lists }: { lists: DashboardConfig['tasks'] }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const { data, failed } = usePolled(api.tasks, TASKS_REFRESH_MS)
  const [active, setActive] = React.useState(lists[0]?.id ?? '')
  const current = data?.lists.find((list) => list.id === active) ?? data?.lists[0]
  const due = (value: string | null | undefined) => {
    if (!value) return null
    const date = new Date(value.length === 10 ? `${value}T00:00:00` : value)
    if (Number.isNaN(date.getTime())) return null
    return new Intl.DateTimeFormat(i18n.language, { weekday: 'short', day: 'numeric', month: 'numeric' }).format(date)
  }
  let note: string | null = null
  if (!data) note = t(failed ? 'tasks.failed' : 'common.loading')
  else if (current?.error) note = t('tasks.failed')
  else if (!current || current.items.length === 0) note = t('tasks.empty')
  return (
    <div className="wd-card wd-tasks">
      <h3 className="wd-card__h"><Icon name="checklist" size={18} />{t('tasks.title')}</h3>
      {lists.length > 1 && (
        <div className="wd-seg" role="tablist">
          {lists.map((list) => {
            const count = data?.lists.find((item) => item.id === list.id)?.count
            const selected = (current?.id ?? active) === list.id
            return (
              <button
                key={list.id} type="button" role="tab" aria-selected={selected}
                className={`wd-segbtn wd-press wd-num${selected ? ' wd-segbtn--on' : ''}`}
                onClick={() => setActive(list.id)}
              >
                {list.label}{count ? ` ${count}` : ''}
              </button>
            )
          })}
        </div>
      )}
      <div className="wd-tasks__list">
        {note && <div className="wd-quiet">{note}</div>}
        {!note && current!.items.slice(0, MAX_TASKS_SHOWN).map((item, index) => (
          <div className="wd-task" key={`${item.summary}-${index}`}>
            <Icon name="circle" size={18} />
            <div className="wd-clip">
              <span>{item.summary}</span>
              {due(item.due) && <small>{t('tasks.due', { date: due(item.due) })}</small>}
            </div>
          </div>
        ))}
        {!note && current!.count > MAX_TASKS_SHOWN && (
          <div className="wd-quiet">{t('tasks.more', { count: current!.count - MAX_TASKS_SHOWN })}</div>
        )}
      </div>
    </div>
  )
}

export const Side = React.memo(function Side({ config, client }: { config: DashboardConfig; client: string | null }) {
  const calendar = config.strip.calendar
  const tasks = config.tasks.length > 0
  return (
    <aside className="wd-side">
      <JarvisCard />
      <TimersCard client={config.tablet ? client : null} room={config.tablet?.room ?? null} />
      {/* Calendar and tasks share what is left; one alone takes all of it. */}
      <div className={`wd-side__rest${calendar && tasks ? ' wd-side__rest--two' : ''}`}>
        {calendar && <CalendarCard card={calendar} />}
        {tasks && <TasksCard lists={config.tasks} />}
      </div>
    </aside>
  )
})
