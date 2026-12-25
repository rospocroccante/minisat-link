import { useState } from 'react'

import { celsius, clock, MODE_NAMES, MODES, volts } from './format.ts'
import type { Limit, Station } from './station.ts'
import { TimeChart, type Threshold } from './TimeChart.tsx'

const TABLE_ROWS = 20

function thresholds(limit: Limit, text: (value: number) => string): Threshold[] {
  return [
    { value: limit.critical_low, label: 'critical below' },
    { value: limit.warning_low, label: 'warning below' },
    { value: limit.warning_high, label: 'warning above' },
    { value: limit.critical_high, label: 'critical above' },
  ].flatMap(({ value, label }) => (value === null ? [] : [{ value, label: `${label} ${text(value)}` }]))
}

/** Limits far from the usual values would flatten the line, so only those inside the axis are drawn. */
const within = (low: number, high: number) => (threshold: Threshold) => threshold.value > low && threshold.value < high

export function Telemetry({ station, now }: { station: Station; now: number }) {
  const [selected, setSelected] = useState<number | null>(null)
  const shared = { history: station.history, now, selected, onSelect: setSelected }

  return (
    <section aria-labelledby="telemetry">
      <h2 id="telemetry">Telemetry, last five minutes</h2>
      <TimeChart
        {...shared} title="Mode" height={76} step
        value={(sample) => MODES.indexOf(sample.mode)}
        text={(sample) => MODE_NAMES[sample.mode]}
        ticks={MODES.map((mode, value) => ({ value, label: MODE_NAMES[mode] }))}
      />
      <TimeChart
        {...shared} title="Battery" height={170}
        value={(sample) => sample.battery_mv}
        text={(sample) => volts(sample.battery_mv)}
        ticks={[6600, 7200, 7800, 8400].map((value) => ({ value, label: volts(value) }))}
        thresholds={thresholds(station.limits.battery_mv, volts).filter(within(6600, 8400))}
      />
      <TimeChart
        {...shared} title="Temperature" height={150} timeAxis
        value={(sample) => sample.temperature_c}
        text={(sample) => celsius(sample.temperature_c)}
        ticks={[10, 20, 30, 40].map((value) => ({ value, label: `${value} °C` }))}
        thresholds={thresholds(station.limits.temperature_c, celsius).filter(within(10, 40))}
      />
      <details>
        <summary>Last {TABLE_ROWS} samples as a table</summary>
        <table>
          <thead>
            <tr>
              <th>Received</th>
              <th>Mode</th>
              <th className="number">Battery</th>
              <th className="number">Temperature</th>
              <th className="number">Uptime</th>
            </tr>
          </thead>
          <tbody>
            {station.history
              .slice(-TABLE_ROWS)
              .reverse()
              .map((sample) => (
                <tr key={sample.received_at}>
                  <td>{clock(sample.received_at)}</td>
                  <td>{MODE_NAMES[sample.mode]}</td>
                  <td className="number">{volts(sample.battery_mv)}</td>
                  <td className="number">{celsius(sample.temperature_c)}</td>
                  <td className="number">{sample.uptime_s} s</td>
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </section>
  )
}
