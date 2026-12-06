import React from 'react'
import { useTranslation } from 'react-i18next'
import type { AdminGroupConfig, CheckResult, CheckView, DashboardConfig, EntityRef, PipelineStatus } from '../lib/api'
import { api } from '../lib/api'
import { isUnavailable, num } from '../lib/format'
import { Icon } from '../lib/icons'
import { usePolled } from '../lib/polling'
import { useEntity } from '../lib/store'
import { Lines } from './House'
import { Section, Sheet } from './Sheet'

// The server answers from a 20 s cache; asking more often gains nothing.
const STATUS_REFRESH_MS = 20 * 1000
const PIPELINE_REFRESH_MS = 60 * 1000

/** A value with its unit; on/off sensors read as words. */
function Value({ entity }: { entity: string }) {
  const { t, i18n } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  if (isUnavailable(state)) return <span className="wd-quiet">–</span>
  if (entity.startsWith('binary_sensor.')) {
    // "problem" sensors are on when something is wrong; everything else on when fine.
    const good = state!.a.device_class === 'problem' ? state!.s === 'off' : state!.s === 'on'
    return <b className={good ? 'wd-ok' : 'wd-bad'}>{t(good ? 'admin.good' : 'admin.bad')}</b>
  }
  const unit = typeof state!.a.unit_of_measurement === 'string' ? state!.a.unit_of_measurement : ''
  const digits = unit === '°C' ? 0 : Number(state!.s) % 1 ? 1 : 0
  const value = num(state!.s, i18n.language, digits)
  return <b className="wd-num">{value !== null ? `${value}${unit ? ` ${unit}` : ''}` : state!.s}</b>
}

function Temperature({ entity }: { entity: string }) {
  const { i18n } = useTranslation('wall_dashboard')
  const state = useEntity(entity)
  const value = isUnavailable(state) ? null : Number(state!.s)
  if (value === null || !Number.isFinite(value)) return null
  const tone = value >= 80 ? ' wd-bad' : value >= 65 ? ' wd-warnt' : ''
  return (
    <span className={`wd-temp wd-num${tone}`}>
      <Icon name="thermostat" size={16} />{num(value, i18n.language, 0)}°
    </span>
  )
}

function CheckRow({ check, result }: { check: CheckView; result: CheckResult | undefined }) {
  const { t } = useTranslation('wall_dashboard')
  const state = result === undefined ? 'wait' : result.ok ? 'up' : 'down'
  return (
    <div className={`wd-hrow wd-hrow--${state === 'down' ? 'down' : 'plain'}`}>
      <i className={`wd-dot wd-dot--${state}`} aria-hidden="true" />
      <Icon name={check.icon} size={20} />
      <Lines
        title={check.name}
        value={state === 'wait' ? t('admin.checking') : state === 'down' ? result!.detail ?? t('admin.offline') : t('admin.online')}
      />
      {check.temperature && <Temperature entity={check.temperature} />}
    </div>
  )
}

function GroupCard({ group }: { group: AdminGroupConfig }) {
  return (
    <Section title={group.title} icon={group.icon}>
      {group.values.map((item: EntityRef) => (
        <div key={item.entity} className="wd-kvrow">
          <span className="wd-clip">{item.name ?? item.entity}</span>
          <Value entity={item.entity} />
        </div>
      ))}
    </Section>
  )
}

const PIPELINE_ICON: Record<PipelineStatus, string> = { waiting: 'notifications', work: 'progress', open: 'circle', review: 'check_circle' }

function PipelineColumn() {
  const { t } = useTranslation('wall_dashboard')
  const { data, failed } = usePolled(api.pipeline, PIPELINE_REFRESH_MS)
  // Only there when there is something to show (or something to fix).
  if (!data && !failed) return null
  if (data && data.configured && data.tasks.length === 0 && !data.errors?.length) return null
  const note = !data ? t('admin.pipeline_failed')
    : !data.configured ? t('admin.pipeline_setup')
    : data.errors?.length && !data.tasks.length ? t('admin.pipeline_failed') : null
  return (
    <Section title={t('admin.pipeline')} icon="account_tree" className="wd-pipe">
      {note && <div className="wd-quiet">{note}</div>}
      {data?.tasks.map((task, index) => (
        <div key={`${task.title}-${index}`} className={`wd-ptask wd-ptask--${task.status}`}>
          <Icon name={PIPELINE_ICON[task.status]} size={18} />
          <span className="wd-ptask__t">{task.title}</span>
          <small>{t(`admin.status.${task.status}`)}</small>
        </div>
      ))}
    </Section>
  )
}

export function AdminPanel({ config, client, onClose }: { config: DashboardConfig; client: string | null; onClose: () => void }) {
  const { t } = useTranslation('wall_dashboard')
  const { nodes, apps, groups, jarvis } = config.admin
  const checks = nodes.length + apps.length > 0
  const { data } = usePolled(api.adminStatus, STATUS_REFRESH_MS, checks)
  const down = data ? [...data.nodes, ...data.apps].filter((r) => !r.ok).length : 0
  const head = data && checks ? (
    <span className={`wd-chip${down ? ' wd-chip--down' : ' wd-chip--ok'}`}>
      <Icon name={down ? 'error' : 'check_circle'} size={16} />
      {down ? t('admin.down', { count: down }) : t('admin.all_up')}
    </span>
  ) : null
  return (
    <Sheet title={t('admin.title')} icon="dns" scope="panel:admin" client={client} head={head} onClose={onClose}>
      <div className="wd-admin">
        {checks && (
          <div className="wd-admin__col">
            {nodes.length > 0 && (
              <Section title={t('admin.nodes')} icon="dns">
                {nodes.map((check, index) => <CheckRow key={check.name} check={check} result={data?.nodes[index]} />)}
              </Section>
            )}
            {apps.length > 0 && (
              <Section title={t('admin.apps')} icon="apps">
                {apps.map((check, index) => <CheckRow key={check.name} check={check} result={data?.apps[index]} />)}
              </Section>
            )}
          </div>
        )}
        {groups.length > 0 && (
          <div className="wd-admin__col">{groups.map((group) => <GroupCard key={group.title} group={group} />)}</div>
        )}
        {jarvis && <PipelineColumn />}
      </div>
    </Sheet>
  )
}
