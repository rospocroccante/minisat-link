import { useState, type FormEvent } from 'react'

import { clock, commandText, MODE_NAMES, MODES } from './format.ts'
import { Icon, type Tone } from './Icon.tsx'
import type { Command } from './station.ts'
import { sendCommand } from './useStation.ts'

const REFUSALS_SHOWN = 5

interface Refusal {
  time: number
  command: string
  reason: string
}

export function CommandPanel({ connected }: { connected: boolean }) {
  const [interval, setInterval] = useState('1000')
  const [refusals, setRefusals] = useState<Refusal[]>([]) // newest first

  const send = async (name: Command['name'], value: Command['value'] = null) => {
    const reason = await sendCommand(name, value)
    if (reason === null) return
    setRefusals((before) => [{ time: Date.now() / 1000, command: commandText({ name, value }), reason }, ...before])
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    void send('set_hk_interval', Number(interval))
  }

  return (
    <section aria-labelledby="commands">
      <h2 id="commands">Commands</h2>
      <fieldset disabled={!connected}>
        <div className="controls">
          <span className="label" id="mode">Set mode</span>
          <div className="buttons" role="group" aria-labelledby="mode">
            {MODES.map((mode) => (
              <button key={mode} type="button" onClick={() => void send('set_mode', mode)}>
                {MODE_NAMES[mode]}
              </button>
            ))}
          </div>
          <label className="label" htmlFor="interval">Telemetry interval</label>
          <form className="buttons" onSubmit={submit}>
            <input
              id="interval" type="number" min={200} max={10000} step={1} required
              value={interval} onChange={(event) => setInterval(event.target.value)}
            />
            <span>ms</span>
            <button type="submit">Send</button>
          </form>
          <span className="label">Link check</span>
          <div className="buttons">
            <button type="button" onClick={() => void send('ping')}>Ping</button>
          </div>
        </div>
      </fieldset>
      <p className="hint">
        The spacecraft decides: it refuses payload mode from safe mode or on a low battery. The interval goes from 200 to
        10000 ms.
      </p>
      {refusals.length > 0 && (
        <div className="refusals" role="alert">
          <p className="status">
            <Icon tone="critical" /> {refusals.length === 1 ? '1 command' : `${refusals.length} commands`} not sent
            <button type="button" onClick={() => setRefusals([])}>Clear</button>
          </p>
          <ul>
            {refusals.slice(0, REFUSALS_SHOWN).map((refusal, index) => (
              <li key={refusals.length - index}>
                {clock(refusal.time)} {refusal.command}: {refusal.reason}
              </li>
            ))}
            {refusals.length > REFUSALS_SHOWN && <li>and {refusals.length - REFUSALS_SHOWN} earlier</li>}
          </ul>
        </div>
      )}
    </section>
  )
}

/** The two reports of the spacecraft, each on its own, and what is known when one is missing. */
function report(command: Command, stage: 'acceptance' | 'completion'): { tone: Tone; text: string } | null {
  const outcome = command[stage]
  if (outcome === 'ok') return { tone: 'good', text: stage === 'acceptance' ? 'accepted' : 'completed' }
  if (outcome === 'failed') return { tone: 'critical', text: stage === 'acceptance' ? 'rejected' : 'failed' }
  if (command.state === 'rejected') return null // never executed, so no completion to wait for
  if (command.state === 'unknown') return { tone: 'unknown', text: stage === 'acceptance' ? 'no report' : 'unknown' }
  return { tone: 'waiting', text: 'waiting' }
}

function Report({ command, stage }: { command: Command; stage: 'acceptance' | 'completion' }) {
  const shown = report(command, stage)
  if (!shown) return <td className="muted">not executed</td>
  return (
    <td>
      <span className="status"><Icon tone={shown.tone} /> {shown.text}</span>
    </td>
  )
}

export function CommandLog({ commands }: { commands: Command[] }) {
  return (
    <section aria-labelledby="log">
      <h2 id="log">Command log</h2>
      {commands.length === 0 ? (
        <p className="hint">No commands sent yet.</p>
      ) : (
        <div className="scroll" tabIndex={0} role="region" aria-labelledby="log">
          <table>
            <thead>
              <tr>
                <th>Sent</th>
                <th className="number count">Count</th>
                <th>Command</th>
                <th>Acceptance</th>
                <th>Completion</th>
                <th className="number">Attempts</th>
              </tr>
            </thead>
            {commands.map((command) => (
              <tbody key={`${command.sequence} ${command.created}`}>
                <tr>
                  <td>{clock(command.created)}</td>
                  <td className="number count">{command.sequence}</td>
                  <td>{commandText(command)}</td>
                  <Report command={command} stage="acceptance" />
                  <Report command={command} stage="completion" />
                  <td className="number">{command.attempts}</td>
                </tr>
                {command.reason && (
                  <tr className="reason">
                    <td colSpan={2} />
                    <td colSpan={4}>{command.reason}</td>
                  </tr>
                )}
              </tbody>
            ))}
          </table>
        </div>
      )}
    </section>
  )
}
