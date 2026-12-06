import React from 'react'
import { useTranslation } from 'react-i18next'
import { Icon } from '../lib/icons'
import { Stream } from '../lib/store'

/**
 * The frame every house-wide popup shares: scrim, title row, close button,
 * Escape, focus. `scope` streams a panel's own entities (`panel:covers`)
 * while it is open — like a room popup does for its room.
 */
export function Sheet({
  title, icon, size = 'wide', scope, client, head, onClose, children,
}: {
  title: string
  icon: string
  size?: 'wide' | 'mid'
  scope?: string
  client: string | null
  head?: React.ReactNode
  onClose: () => void
  children: React.ReactNode
}) {
  const { t } = useTranslation('wall_dashboard')
  const dialog = React.useRef<HTMLDivElement>(null)

  React.useEffect(() => {
    if (!scope) return
    const stream = new Stream(scope, client)
    stream.start()
    return () => stream.stop()
  }, [scope, client])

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

  return (
    <>
      <div className="wd-scrim" onClick={onClose} />
      <div
        ref={dialog}
        className={`wd-sheet wd-sheet--${size}`}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
      >
        <div className="wd-sheet__head">
          <span className="wd-sheet__ic"><Icon name={icon} size={22} /></span>
          <h2 className="wd-clip">{title}</h2>
          {head}
          <button type="button" className="wd-iconbtn wd-iconbtn--ink wd-press wd-x" onClick={onClose} aria-label={t('common.close')}>
            <Icon name="close" size={24} />
          </button>
        </div>
        <div className="wd-sheet__body">{children}</div>
      </div>
    </>
  )
}

/** A titled group inside a sheet. */
export function Section({ title, icon, children, className }: {
  title: string
  icon: string
  children: React.ReactNode
  className?: string
}) {
  return (
    <section className={`wd-sec ${className ?? ''}`}>
      <h3 className="wd-card__h"><Icon name={icon} size={18} />{title}</h3>
      {children}
    </section>
  )
}
