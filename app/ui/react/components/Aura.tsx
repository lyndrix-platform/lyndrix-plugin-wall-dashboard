import React from 'react'
import type { DashboardConfig } from '../lib/api'
import { isOn } from '../lib/format'
import { useEntity, useTicking } from '../lib/store'

type Phase = 'day' | 'evening' | 'night'

/** Without house modes the clock decides. */
function phaseByClock(hour: number): Phase {
  if (hour >= 6 && hour < 17) return 'day'
  if (hour >= 17 && hour < 22) return 'evening'
  return 'night'
}

/**
 * The living background: three soft light fields that drift slowly behind the
 * glass cards. Their colours follow the house mode (modes with the ids `day`,
 * `evening`, `night`, `sleeping`), else the time of day. Only `transform` is
 * animated, on layers the GPU keeps — the tiles above never repaint for it.
 */
export const Aura = React.memo(function Aura({ config }: { config: DashboardConfig }) {
  const mode = (id: string) => config.header.modes.find((item) => item.id === id)?.entity
  const day = useEntity(mode('day'))
  const evening = useEntity(mode('evening'))
  const night = useEntity(mode('night'))
  const sleeping = useEntity(mode('sleeping'))
  const clock = useTicking(() => phaseByClock(new Date().getHours()))
  const phase: Phase =
    isOn(sleeping) || isOn(night) ? 'night' : isOn(evening) ? 'evening' : isOn(day) ? 'day' : clock
  return (
    <div className="wd-aura" data-phase={phase} aria-hidden="true">
      <i />
      <i />
      <i />
    </div>
  )
})
