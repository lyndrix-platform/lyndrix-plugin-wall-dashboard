import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DashboardConfig } from '../lib/api'
import { dayMonthText, isUnavailable, num, weekdayText } from '../lib/format'
import { Icon, weatherIcon } from '../lib/icons'
import { useEntity, useTicking } from '../lib/store'
import { Clock } from './Header'

type NightValueConfig = DashboardConfig['night']['values'][number]

function NightValue({ value }: { value: NightValueConfig }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const state = useEntity(value.entity)
  if (isUnavailable(state)) return null
  let text: string
  let icon = value.icon
  if (value.entity.startsWith('weather.')) {
    const temperature = num(state!.a.temperature, i18n.language)
    text = `${temperature !== null ? `${temperature}° ` : ''}${t(`weather.${state!.s}`, { defaultValue: state!.s })}`
    if (value.icon === 'info') icon = weatherIcon(state!.s)
  } else if (state!.a.device_class === 'timestamp') {
    const date = new Date(state!.s)
    text = Number.isNaN(date.getTime())
      ? state!.s
      : new Intl.DateTimeFormat(i18n.language, { weekday: 'short', hour: '2-digit', minute: '2-digit' }).format(date)
  } else {
    const number = num(state!.s, i18n.language, 0)
    const unit = typeof state!.a.unit_of_measurement === 'string' ? ` ${state!.a.unit_of_measurement}` : ''
    text = number !== null && unit ? `${number}${unit}` : state!.s
  }
  return (
    <span>
      <Icon name={icon} size={24} />
      {value.label ? `${value.label} ${text}` : text}
    </span>
  )
}

/** Black screen, amber clock, at most three values. A tap anywhere wakes the dashboard. */
export function Night({ config, onWake }: { config: DashboardConfig; onWake: () => void }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const dayKey = useTicking(() => new Date().toDateString())
  const now = new Date(dayKey)
  // The screen stays on all night: move the block a few pixels every minute so
  // nothing burns in.
  const minute = useTicking(() => new Date().getMinutes())
  const shift = { transform: `translate(${((minute * 7) % 25) - 12}px, ${((minute * 5) % 17) - 8}px)` }
  return (
    <button type="button" className="wd-night" onClick={onWake} aria-label={t('night.wake')}>
      <div className="wd-night__c" style={shift}>
        <Clock className="wd-night__hh" />
        <div className="wd-night__dd">{weekdayText(now, i18n.language)} · {dayMonthText(now, i18n.language)}</div>
        {config.night.values.length > 0 && (
          <div className="wd-night__mid wd-num">
            {config.night.values.slice(0, 3).map((value) => <NightValue key={value.entity} value={value} />)}
          </div>
        )}
      </div>
      <div className="wd-night__foot">
        <span><i className="wd-night__dot" />{t('jarvis.offline')}</span>
        <span>{t('night.hint')}</span>
      </div>
    </button>
  )
}
