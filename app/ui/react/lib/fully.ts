// Fully Kiosk Browser bridge. Inside Fully (with "Enable JavaScript Interface"
// on) `window.fully` exists; everywhere else every call is a no-op, so the
// dashboard runs unchanged in a desktop browser.
//
// Reference: Fully Kiosk Browser → JavaScript interface (setScreenBrightness,
// getScreenBrightness, bind). Not exercised on a device yet — see README.

interface FullyApi {
  getScreenBrightness?: () => number
  setScreenBrightness?: (level: number) => void
  bind?: (event: string, code: string) => void
}

const fully = (): FullyApi | undefined => (window as unknown as { fully?: FullyApi }).fully

export const inFully = (): boolean => fully() !== undefined

let savedBrightness: number | null = null

/** Dim the screen for the night view, remembering the level to restore. */
export function dimScreen(level: number) {
  const f = fully()
  if (!f?.setScreenBrightness) return
  try {
    if (savedBrightness === null && f.getScreenBrightness) savedBrightness = f.getScreenBrightness()
    f.setScreenBrightness(level)
  } catch (err) {
    console.warn('wall-dashboard: Fully brightness not set', err)
  }
}

export function restoreScreen() {
  const f = fully()
  if (!f?.setScreenBrightness || savedBrightness === null) return
  try {
    f.setScreenBrightness(savedBrightness)
  } catch (err) {
    console.warn('wall-dashboard: Fully brightness not restored', err)
  }
  savedBrightness = null
}

const MOTION_HOOK = '__wallDashboardMotion'

/** Call `handler` when Fully's motion detection fires. Returns an unsubscribe. */
export function onMotion(handler: () => void): () => void {
  const w = window as unknown as Record<string, unknown>
  w[MOTION_HOOK] = handler
  try {
    // Fully takes a string of code to evaluate, not a function.
    fully()?.bind?.('onMotion', `window.${MOTION_HOOK} && window.${MOTION_HOOK}()`)
  } catch (err) {
    console.warn('wall-dashboard: Fully motion events not bound', err)
  }
  return () => {
    if (w[MOTION_HOOK] === handler) delete w[MOTION_HOOK]
  }
}
