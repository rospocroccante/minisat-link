// What the ground station sends, and how each event changes what the page knows. No React in here.

export type Mode = 'safe' | 'nominal' | 'payload'
export type Parameter = 'battery_mv' | 'temperature_c' | 'storage_errors'
export type Outcome = 'ok' | 'failed'

export interface Sample {
  received_at: number
  mode: Mode
  battery_mv: number
  temperature_c: number
  storage_errors: number
  last_command: number | null // the highest sequence count received on board
  uptime_s: number
  accepted: number
  rejected: number
  hk_interval_ms: number
}

export interface Link {
  received: number
  missing: number
  damaged: number
  quality: number | null
}

export interface Command {
  sequence: number
  name: 'ping' | 'set_mode' | 'set_hk_interval'
  value: string | number | null
  created: number
  attempts: number
  state: 'sent' | 'accepted' | 'completed' | 'rejected' | 'failed' | 'unknown'
  acceptance: Outcome | null
  completion: Outcome | null
  reason: string | null
  confirmed_after: number | null
}

export interface Alarm {
  parameter: Parameter
  level: 'warning' | 'critical'
  limit: number
  since: number
}

export interface Limit {
  critical_low: number | null
  warning_low: number | null
  warning_high: number | null
  critical_high: number | null
}

export interface Station {
  time: number // clock of the ground station when it sent the state
  link: Link
  history: Sample[]
  commands: Command[]
  alarms: Alarm[]
  limits: Record<Parameter, Limit>
}

export type StationEvent =
  | { type: 'state'; data: Station }
  | { type: 'link'; data: Link }
  | { type: 'housekeeping'; data: Sample }
  | { type: 'command'; data: Command }
  | { type: 'alarms'; data: Alarm[] }

export const HISTORY_SECONDS = 300
const COMMANDS_SHOWN = 50

export function apply(station: Station | null, event: StationEvent): Station | null {
  if (event.type === 'state') return event.data
  if (station === null) return null
  switch (event.type) {
    case 'link':
      return { ...station, link: event.data }
    case 'alarms':
      return { ...station, alarms: event.data }
    case 'housekeeping': {
      const start = event.data.received_at - HISTORY_SECONDS
      return { ...station, history: [...station.history.filter((s) => s.received_at >= start), event.data] }
    }
    case 'command': {
      const same = (c: Command) => c.sequence === event.data.sequence && c.created === event.data.created
      const commands = station.commands.some(same)
        ? station.commands.map((c) => (same(c) ? event.data : c))
        : [event.data, ...station.commands].slice(0, COMMANDS_SHOWN)
      return { ...station, commands }
    }
  }
}

/** Seconds without telemetry before it counts as stale. Lost packets alone rarely make five gaps in a row. */
export function staleAfter(sample: Sample): number {
  return Math.max(3, (5 * sample.hk_interval_ms) / 1000)
}

export interface Gap {
  from: number
  to: number
}

/** Periods without telemetry, the one still going on included. */
export function gaps(history: Sample[], now: number): Gap[] {
  return history.flatMap((sample, index) => {
    const to = history[index + 1]?.received_at ?? now
    return to - sample.received_at > staleAfter(sample) ? [{ from: sample.received_at, to }] : []
  })
}

/** Cuts the history where a gap starts, so that no line is drawn over missing data. */
export function segments(history: Sample[]): Sample[][] {
  const parts: Sample[][] = []
  history.forEach((sample, index) => {
    const previous = history[index - 1]
    if (previous && sample.received_at - previous.received_at <= staleAfter(previous)) parts.at(-1)?.push(sample)
    else parts.push([sample])
  })
  return parts
}

export function nearest(history: Sample[], time: number): Sample | undefined {
  return history.reduce<Sample | undefined>(
    (best, sample) =>
      best && Math.abs(best.received_at - time) <= Math.abs(sample.received_at - time) ? best : sample,
    undefined,
  )
}

/** Which minutes of the time axis get a label. One needs about 70 px. */
export function minuteTicks(plotWidth: number): number[] {
  return plotWidth < 420 ? [4, 2, 0] : [5, 4, 3, 2, 1, 0]
}
