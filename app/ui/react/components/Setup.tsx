import React from 'react'
import { useTranslation } from 'react-i18next'
import type { StatusView } from '../lib/api'
import { ApiError, api } from '../lib/api'
import { Icon } from '../lib/icons'

/**
 * Where the dashboard configuration (YAML) is stored and checked. Shown when
 * nothing is configured yet, and from the gear in the header. Needs the
 * `config:manage` permission — a tablet account never gets here.
 */
export function Setup({ onDone, canClose }: { onDone: () => void; canClose: boolean }) {
  const { t } = useTranslation('wall_dashboard')
  const [yaml, setYaml] = React.useState('')
  const [status, setStatus] = React.useState<StatusView | null>(null)
  const [allowed, setAllowed] = React.useState<boolean | null>(null)
  const [errors, setErrors] = React.useState<string[]>([])
  const [note, setNote] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  React.useEffect(() => {
    let alive = true
    api.status().then((value) => alive && setStatus(value), () => undefined)
    api.rawConfig().then(
      (doc) => {
        if (!alive) return
        setYaml(doc.yaml)
        setAllowed(true)
      },
      // 404: nothing stored yet (allowed, empty). 403: this account may not edit.
      (err) => alive && setAllowed(!(err instanceof ApiError && err.status === 403)),
    )
    return () => {
      alive = false
    }
  }, [])

  const fail = (err: unknown) => {
    if (err instanceof ApiError && err.errors.length) setErrors(err.errors)
    else setErrors([err instanceof ApiError && err.status ? err.message : t('errors.network')])
  }
  const check = () => {
    setBusy(true)
    setNote(null)
    api.validateConfig(yaml)
      .then((result) => {
        setErrors(result.errors)
        if (result.valid && result.summary) setNote(t('setup.valid', result.summary))
      }, fail)
      .finally(() => setBusy(false))
  }
  const save = () => {
    setBusy(true)
    setNote(null)
    api.saveConfig(yaml)
      .then(() => {
        setErrors([])
        onDone()
      }, fail)
      .finally(() => setBusy(false))
  }

  const ha = status?.settings
  return (
    <div className="wd-center">
      <div className="wd-setup">
        <h2>{t('setup.title')}</h2>
        {allowed === false ? (
          <p>{t('setup.forbidden')}</p>
        ) : (
          <>
            <p>{t('setup.intro')}</p>
            <ol>
              <li>
                {t('setup.step_settings')}{' '}
                {ha && <b>{t(ha.demo_mode ? 'setup.ha_demo' : ha.ha_url_set && ha.ha_token_set ? 'setup.ha_set' : 'setup.ha_missing')}</b>}
              </li>
              <li>{t('setup.step_yaml')} <code>examples/dashboard.example.yaml</code></li>
            </ol>
            <label className="wd-sr" htmlFor="wd-yaml">{t('setup.yaml_label')}</label>
            <textarea
              id="wd-yaml" className="wd-yaml" spellCheck={false} value={yaml}
              placeholder={'version: 1\ntitle: …\nrooms:\n  - id: …'}
              onChange={(event) => setYaml(event.target.value)}
            />
            {errors.length > 0 && (
              <ul className="wd-errors" role="alert">
                {errors.slice(0, 8).map((line) => <li key={line}>{line}</li>)}
                {errors.length > 8 && <li>{t('setup.more_errors', { count: errors.length - 8 })}</li>}
              </ul>
            )}
            {note && <p className="wd-okline" role="status"><Icon name="check" size={18} />{note}</p>}
          </>
        )}
        <div className="wd-dialog__row">
          {canClose && <button type="button" className="wd-btn wd-press" onClick={onDone}>{t('common.close')}</button>}
          {allowed !== false && (
            <>
              <button type="button" className="wd-btn wd-press" disabled={busy || !yaml.trim()} onClick={check}>{t('setup.check')}</button>
              <button type="button" className="wd-btn wd-btn--primary wd-press" disabled={busy || !yaml.trim()} onClick={save}>{t('setup.save')}</button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
