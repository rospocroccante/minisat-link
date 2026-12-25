import assert from 'node:assert/strict'
import { test } from 'node:test'

import { apply, gaps, minuteTicks, nearest, segments, staleAfter, type Command, type Sample, type Station } from './station.ts'

const sample = (received_at: number, hk_interval_ms = 1000): Sample => ({
  received_at, hk_interval_ms, mode: 'safe', battery_mv: 8000, temperature_c: 15, uptime_s: 0, accepted: 0, rejected: 0, storage_errors: 0, last_command: null,
})

const command = (sequence: number, created: number, state: Command['state'] = 'sent'): Command => ({
  sequence, created, state, name: 'ping', value: null, attempts: 1, acceptance: null, completion: null,
  reason: null, confirmed_after: null,
})

const noLimit = { critical_low: null, warning_low: null, warning_high: null, critical_high: null }
const station: Station = {
  time: 0,
  link: { received: 0, missing: 0, damaged: 0, quality: null },
  history: [sample(100)],
  commands: [command(1, 10)],
  alarms: [],
  limits: { battery_mv: noLimit, temperature_c: noLimit, storage_errors: noLimit },
}

test('events before the first state are ignored', () => {
  assert.equal(apply(null, { type: 'housekeeping', data: sample(1) }), null)
  assert.equal(apply(null, { type: 'state', data: station }), station)
})

test('history keeps the last five minutes', () => {
  const next = apply(station, { type: 'housekeeping', data: sample(401) })
  assert.deepEqual(next?.history.map((s) => s.received_at), [401])
})

test('a command is updated in place, and a reused sequence count is another command', () => {
  const updated = apply(station, { type: 'command', data: command(1, 10, 'completed') })
  assert.deepEqual(updated?.commands.map((c) => c.state), ['completed'])
  const added = apply(station, { type: 'command', data: command(1, 20) })
  assert.deepEqual(added?.commands.map((c) => c.created), [20, 10])
})

test('telemetry gets stale after five intervals, and never before three seconds', () => {
  assert.equal(staleAfter(sample(0, 200)), 3)
  assert.equal(staleAfter(sample(0, 10_000)), 50)
})

test('lines break where telemetry was missing', () => {
  const history = [0, 1, 3, 20, 21].map((time) => sample(time))
  assert.deepEqual(segments(history).map((part) => part.length), [3, 2])
  assert.deepEqual(gaps(history, 22), [{ from: 3, to: 20 }])
  assert.deepEqual(gaps(history, 60), [{ from: 3, to: 20 }, { from: 21, to: 60 }])
})

test('the crosshair finds the nearest sample', () => {
  assert.equal(nearest([sample(0), sample(10)], 7)?.received_at, 10)
  assert.equal(nearest([], 7), undefined)
})

test('time labels have room on a narrow screen', () => {
  assert.deepEqual(minuteTicks(900), [5, 4, 3, 2, 1, 0])
  assert.deepEqual(minuteTicks(280), [4, 2, 0])
})
