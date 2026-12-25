import type { Alarm, Command, Mode, Parameter } from './station.ts'

export const volts = (millivolts: number) => `${(millivolts / 1000).toFixed(2)} V`
export const celsius = (degrees: number) => `${degrees.toFixed(1)} °C`
export const clock = (time: number) => new Date(time * 1000).toLocaleTimeString('en-GB')

export function duration(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds))
  if (whole < 60) return `${whole} s`
  if (whole < 3600) return `${Math.floor(whole / 60)} min ${whole % 60} s`
  return `${Math.floor(whole / 3600)} h ${Math.floor((whole % 3600) / 60)} min`
}

export const PARAMETERS: Record<Parameter, { name: string; text: (value: number) => string }> = {
  battery_mv: { name: 'Battery', text: volts },
  temperature_c: { name: 'Temperature', text: celsius },
  storage_errors: { name: 'On-board storage errors', text: String },
}

export const MODES: Mode[] = ['safe', 'nominal', 'payload']
export const MODE_NAMES: Record<Mode, string> = { safe: 'Safe', nominal: 'Nominal', payload: 'Payload' }

export function commandText(command: Pick<Command, 'name' | 'value'>): string {
  if (command.name === 'set_mode') return `Set mode ${command.value}`
  if (command.name === 'set_hk_interval') return `Telemetry every ${command.value} ms`
  return 'Ping'
}

export function alarmText(alarm: Alarm): string {
  const { name, text } = PARAMETERS[alarm.parameter]
  return `${name} ${alarm.level}, limit ${text(alarm.limit)}, since ${clock(alarm.since)}`
}
