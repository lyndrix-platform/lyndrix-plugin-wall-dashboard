// Formatting helpers. Everything takes the UI language so numbers and dates
// read the way the household writes them.
import type { EntityState } from './api'

export const isUnavailable = (state: EntityState | undefined): boolean =>
  !state || state.s === 'unavailable' || state.s === 'unknown'

export const isOn = (state: EntityState | undefined): boolean => state?.s === 'on'

export function num(value: unknown, lang: string, digits = 0): string | null {
  const n = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : NaN
  if (!Number.isFinite(n)) return null
  return new Intl.NumberFormat(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(n)
}

/** Brightness attribute (0–255) → percent, at least 1 for a light that is on. */
export function brightnessPct(state: EntityState | undefined): number | null {
  const raw = state?.a.brightness
  if (typeof raw !== 'number') return null
  return Math.max(1, Math.round((raw / 255) * 100))
}

export const clockText = (date: Date, lang: string): string =>
  new Intl.DateTimeFormat(lang, { hour: '2-digit', minute: '2-digit' }).format(date)

export const weekdayText = (date: Date, lang: string): string =>
  new Intl.DateTimeFormat(lang, { weekday: 'long' }).format(date)

export const dayMonthText = (date: Date, lang: string): string =>
  new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'long' }).format(date)

/** 07:12 below an hour, 0:31 h above. */
export function countdownText(remainingMs: number): string {
  const total = Math.max(0, Math.ceil(remainingMs / 1000))
  const two = (n: number) => String(n).padStart(2, '0')
  if (total >= 3600) return `${Math.floor(total / 3600)}:${two(Math.floor((total % 3600) / 60))} h`
  return `${two(Math.floor(total / 60))}:${two(total % 60)}`
}

/** Minutes since an epoch-seconds timestamp, never negative. */
export const minutesSince = (epochSeconds: number | null, nowMs: number): number | null =>
  epochSeconds === null ? null : Math.max(0, Math.floor((nowMs / 1000 - epochSeconds) / 60))

const sameDay = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()

/** Start of a calendar event as a local Date ("2026-12-08" is local midnight, not UTC). */
export function eventStart(startIso: string, allDay: boolean): Date | null {
  const start = new Date(allDay ? `${startIso.slice(0, 10)}T00:00:00` : startIso)
  return Number.isNaN(start.getTime()) ? null : start
}

/** Calendar day heading: "today", "tomorrow" or "Montag, 8. Dez.". */
export function dayHeading(day: Date, lang: string, labels: { today: string; tomorrow: string }, now = new Date()): string {
  if (sameDay(day, now)) return labels.today
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1)
  if (sameDay(day, tomorrow)) return labels.tomorrow
  return new Intl.DateTimeFormat(lang, { weekday: 'long', day: 'numeric', month: 'short' }).format(day)
}

export const clockTime = (date: Date, lang: string): string =>
  new Intl.DateTimeFormat(lang, { hour: 'numeric', minute: '2-digit' }).format(date)

export const dayKey = (date: Date): string => `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`

/** "HH:MM" window that may cross midnight. */
export function inTimeWindow(start: string | undefined, end: string | undefined, now: Date): boolean {
  if (!start || !end) return false
  const minutes = (text: string) => Number(text.slice(0, 2)) * 60 + Number(text.slice(3, 5))
  const from = minutes(start)
  const to = minutes(end)
  const current = now.getHours() * 60 + now.getMinutes()
  return from <= to ? current >= from && current < to : current >= from || current < to
}
