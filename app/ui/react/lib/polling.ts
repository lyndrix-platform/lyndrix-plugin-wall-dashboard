import * as React from 'react'
import { useLink } from './store'

export interface Polled<T> { data: T | null; failed: boolean }

/**
 * Fetch something that is not part of the live stream (calendar, task lists)
 * now, every `intervalMs`, and again whenever the link to Home Assistant
 * comes back. Keeps the last good answer while a refresh fails.
 */
export function usePolled<T>(load: () => Promise<T>, intervalMs: number, enabled = true): Polled<T> {
  const [state, setState] = React.useState<Polled<T>>({ data: null, failed: false })
  const connected = useLink().ha?.connected === true
  const loadRef = React.useRef(load)
  loadRef.current = load
  React.useEffect(() => {
    if (!enabled) return
    let alive = true
    const run = () => {
      if (document.visibilityState === 'hidden') return
      loadRef.current().then(
        (data) => alive && setState({ data, failed: false }),
        () => alive && setState((old) => ({ data: old.data, failed: true })),
      )
    }
    run()
    const handle = window.setInterval(run, intervalMs)
    return () => {
      alive = false
      window.clearInterval(handle)
    }
  }, [enabled, intervalMs, connected])
  return state
}
