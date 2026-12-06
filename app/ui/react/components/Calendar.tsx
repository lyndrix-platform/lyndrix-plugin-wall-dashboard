import React from 'react'
import { useTranslation } from 'react-i18next'
import type { CalendarEvent, DashboardConfig } from '../lib/api'
import { api } from '../lib/api'
import { clockTime, dayHeading, dayKey, eventStart, isUnavailable } from '../lib/format'
import { Icon } from '../lib/icons'
import { usePolled } from '../lib/polling'
import { useEntity, useTicking } from '../lib/store'

const CALENDAR_REFRESH_MS = 10 * 60 * 1000
// More than fits; the list is cut at the card's bottom edge with a fade.
const MAX_EVENTS = 12

interface Day { key: string; date: Date; events: { event: CalendarEvent; start: Date }[] }

function groupByDay(events: CalendarEvent[]): Day[] {
  const days: Day[] = []
  for (const event of events.slice(0, MAX_EVENTS)) {
    const start = eventStart(event.start, event.all_day)
    if (!start) continue
    const key = dayKey(start)
    let day = days[days.length - 1]
    if (!day || day.key !== key) {
      day = { key, date: new Date(start.getFullYear(), start.getMonth(), start.getDate()), events: [] }
      days.push(day)
    }
    // All-day entries lead their day.
    if (event.all_day) day.events.splice(day.events.filter((item) => item.event.all_day).length, 0, { event, start })
    else day.events.push({ event, start })
  }
  return days
}

function WasteRow({ entity }: { entity: string }) {
  const { t } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  if (isUnavailable(state) || !state!.s) return null
  return (
    <div className="wd-cal__waste wd-live">
      <Icon name="delete" size={16} />
      <b>{t('calendar.waste')}</b>
      <span className="wd-clip">{state!.s}</span>
    </div>
  )
}

/** Agenda for the side column: the next days, grouped, all-day entries first. */
export function CalendarCard({ card }: { card: NonNullable<DashboardConfig['strip']['calendar']> }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const { data, failed } = usePolled(api.calendar, CALENDAR_REFRESH_MS, card.entities.length > 0)
  // "Today"/"tomorrow" move at midnight without a new fetch.
  const today = useTicking(() => dayKey(new Date()))
  const days = React.useMemo(() => groupByDay(data?.events ?? []), [data, today])
  const labels = { today: t('calendar.today'), tomorrow: t('calendar.tomorrow') }
  return (
    <div className="wd-card wd-cal">
      <h3 className="wd-card__h"><Icon name="calendar_month" size={18} />{t('calendar.title')}</h3>
      <div className="wd-cal__list">
        {days.map((day) => (
          <section key={day.key} className="wd-cal__day">
            <h4>{dayHeading(day.date, i18n.language, labels)}</h4>
            {day.events.map(({ event, start }, index) => (
              <div className={`wd-ev${event.all_day ? ' wd-ev--allday' : ''}`} key={`${event.start}-${index}`}>
                <b className="wd-num">{event.all_day ? t('calendar.all_day') : clockTime(start, i18n.language)}</b>
                <span className="wd-clip">{event.summary}</span>
              </div>
            ))}
          </section>
        ))}
        {days.length === 0 && card.entities.length > 0 && (
          <div className="wd-quiet">{t(data ? 'calendar.empty' : failed ? 'calendar.failed' : 'common.loading', { days: card.days })}</div>
        )}
      </div>
      {card.waste && <WasteRow entity={card.waste} />}
    </div>
  )
}
