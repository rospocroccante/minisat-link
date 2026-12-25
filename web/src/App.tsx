import type { ReactNode } from 'react'

import { CommandLog, CommandPanel } from './Commands.tsx'
import { alarmText, celsius, duration, MODE_NAMES, volts } from './format.ts'
import { Icon, type Tone } from './Icon.tsx'
import { staleAfter, type Alarm, type Link, type Parameter, type Sample, type Station } from './station.ts'
import { Telemetry } from './Telemetry.tsx'
import { useStation } from './useStation.ts'

function Tile({ label, value, tone, children }: { label: string; value: string; tone?: Tone; children: ReactNode }) {
  return (
    <div className="tile">
      <dt>{label}</dt>
      <dd>
        <span className="value">{tone && <Icon tone={tone} />}{value}</span>
        <span className="detail">{children}</span>
      </dd>
    </div>
  )
}

function Measure(props: { parameter: Parameter; label: string; value: string; alarms: Alarm[]; age: string }) {
  const alarm = props.alarms.find((a) => a.parameter === props.parameter)
  return (
    <Tile label={props.label} value={props.value} tone={alarm?.level}>
      {alarm ? alarm.level : 'within limits'}{props.age}
    </Tile>
  )
}

function Summary({ last, link, alarms, now }: { last: Sample; link: Link; alarms: Alarm[]; now: number }) {
  const age = now - last.received_at
  const stale = age > staleAfter(last)
  const known = stale ? ', last known' : ''
  return (
    <dl className={stale ? 'summary stale' : 'summary'}>
      <Tile label="Telemetry" value={stale ? 'Stale' : 'Live'} tone={stale ? 'critical' : 'good'}>
        last {duration(age)} ago, expected every {last.hk_interval_ms / 1000} s
      </Tile>
      <Tile label="Link quality" value={link.quality === null || stale ? 'No signal' : `${Math.round(link.quality * 100)}%`}>
        {link.received} received, {link.missing} missing, {link.damaged} arrived damaged
      </Tile>
      <Tile label="Mode" value={MODE_NAMES[last.mode]}>
        up {duration(last.uptime_s)}{known}
      </Tile>
      <Measure parameter="battery_mv" label="Battery" value={volts(last.battery_mv)} alarms={alarms} age={known} />
      <Measure
        parameter="temperature_c" label="Temperature" value={celsius(last.temperature_c)} alarms={alarms} age={known}
      />
      <Tile label="Commands on board" value={`${last.accepted} accepted`}>
        {last.rejected} rejected since boot{known}
      </Tile>
    </dl>
  )
}

function Alarms({ alarms }: { alarms: Alarm[] }) {
  return (
    <ul className="alarms" role="status" aria-label="Alarms">
      {alarms.map((alarm) => (
        <li key={alarm.parameter} className={alarm.level}>
          <Icon tone={alarm.level} /> {alarmText(alarm)}
        </li>
      ))}
    </ul>
  )
}

function Console({ station, connected, now }: { station: Station; connected: boolean; now: number }) {
  const last = station.history.at(-1)
  return (
    <>
      <Alarms alarms={station.alarms} />
      {last ? (
        <Summary last={last} link={station.link} alarms={station.alarms} now={now} />
      ) : (
        <p className="notice"><Icon tone="waiting" /> No telemetry yet. Is the flight process running?</p>
      )}
      <div className="columns">
        <Telemetry station={station} now={now} />
        <div>
          <CommandPanel connected={connected} />
          <CommandLog commands={station.commands} />
        </div>
      </div>
    </>
  )
}

export function App() {
  const { station, connected, now } = useStation()
  return (
    <main>
      <header>
        <h1>minisat-link</h1>
        <span className="status" role="status">
          <Icon tone={connected ? 'good' : 'critical'} />
          {connected ? 'Ground station connected' : 'Ground station not reachable, trying again'}
        </span>
      </header>
      {station && <Console station={station} connected={connected} now={now} />}
    </main>
  )
}
