import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

import { clock } from './format.ts'
import { HISTORY_SECONDS, gaps, minuteTicks, nearest, segments, type Sample } from './station.ts'

const MARGIN = { left: 64, right: 12, top: 8, bottom: 8 }
const AXIS_HEIGHT = 20

export interface Threshold {
  value: number
  label: string
}

interface Props {
  title: string
  history: Sample[]
  now: number
  height: number
  value: (sample: Sample) => number
  text: (sample: Sample) => string
  ticks: { value: number; label: string }[] // the first and the last one set the range of the axis
  thresholds?: Threshold[]
  step?: boolean
  timeAxis?: boolean
  selected: number | null // time under the crosshair, shared by all the charts
  onSelect: (time: number | null) => void
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(600)
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width))
    if (ref.current) observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return { ref, width }
}

export function TimeChart(props: Props) {
  const { title, history, now, height, value, text, ticks, thresholds = [], step, timeAxis, selected, onSelect } = props
  const { ref, width } = useWidth()

  const values = history.map(value)
  const low = Math.min(ticks[0]?.value ?? 0, ...values)
  const high = Math.max(ticks.at(-1)?.value ?? 1, ...values)
  const start = now - HISTORY_SECONDS
  const plotRight = width - MARGIN.right
  const x = (time: number) =>
    Math.max(MARGIN.left, MARGIN.left + ((time - start) / HISTORY_SECONDS) * (plotRight - MARGIN.left))
  const y = (v: number) => height - MARGIN.bottom - ((v - low) / (high - low)) * (height - MARGIN.top - MARGIN.bottom)

  const path = (part: Sample[]) =>
    part
      .map((sample, index) => {
        const [px, py] = [x(sample.received_at).toFixed(1), y(value(sample)).toFixed(1)]
        if (index === 0) return `M${px} ${py}`
        return step ? `H${px}V${py}` : `L${px} ${py}`
      })
      .join('')

  const visible = history.filter((sample) => sample.received_at >= start)
  const last = visible.at(-1)
  const marked = selected === null ? undefined : nearest(visible, selected)

  const point = (event: PointerEvent<SVGSVGElement>) => {
    const position = event.clientX - event.currentTarget.getBoundingClientRect().left
    onSelect(start + ((position - MARGIN.left) / (plotRight - MARGIN.left)) * HISTORY_SECONDS)
  }
  const key = (event: KeyboardEvent) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
    if (event.key === 'Escape') onSelect(null)
    if (move === undefined || !last) return
    event.preventDefault()
    const index = marked ? visible.indexOf(marked) + move : visible.length - 1
    onSelect((visible[index] ?? marked ?? last).received_at)
  }

  return (
    <div className="chart" ref={ref}>
      <h3>{title}</h3>
      <svg
        width={width}
        height={height + (timeAxis ? AXIS_HEIGHT : 0)}
        tabIndex={0}
        role="img"
        aria-label={`${title}, last five minutes. ${last ? `Now ${text(last)}.` : 'No telemetry.'} Arrow keys read the samples.`}
        onPointerMove={point}
        onPointerLeave={() => onSelect(null)}
        onKeyDown={key}
        onBlur={() => onSelect(null)}
      >
        {gaps(history, now)
          .filter((gap) => gap.to > start)
          .map((gap) => (
            <g key={gap.from}>
              <rect className="gap" x={x(gap.from)} width={x(gap.to) - x(gap.from)} y={0} height={height} />
              {x(gap.to) - x(gap.from) > 90 && (
                <text x={(x(gap.from) + x(gap.to)) / 2} y={height / 2} textAnchor="middle" dominantBaseline="middle">
                  no telemetry
                </text>
              )}
            </g>
          ))}
        {ticks.map((tick) => (
          <g key={tick.value}>
            <line className="grid" x1={MARGIN.left} x2={plotRight} y1={y(tick.value)} y2={y(tick.value)} />
            <text x={MARGIN.left - 8} y={y(tick.value)} textAnchor="end" dominantBaseline="middle">
              {tick.label}
            </text>
          </g>
        ))}
        {thresholds.map((threshold) => (
          <g key={threshold.label}>
            <line
              className="threshold" x1={MARGIN.left} x2={plotRight}
              y1={y(threshold.value)} y2={y(threshold.value)}
            />
            <text x={MARGIN.left + 6} y={y(threshold.value) - 5}>
              {threshold.label}
            </text>
          </g>
        ))}
        {segments(visible).map((part) => (
          <path key={part[0]?.received_at} className="series" d={path(part)} />
        ))}
        {marked && (
          <line className="crosshair" x1={x(marked.received_at)} x2={x(marked.received_at)} y1={0} y2={height} />
        )}
        {(marked ?? last) && (
          <circle
            className="dot" r={4}
            cx={x((marked ?? last)!.received_at)} cy={y(value((marked ?? last)!))}
          />
        )}
        {timeAxis &&
          minuteTicks(plotRight - MARGIN.left).map((minutes) => (
            <text
              key={minutes} x={x(now - minutes * 60)} y={height + 14}
              textAnchor={minutes === 0 ? 'end' : minutes === 5 ? 'start' : 'middle'}
            >
              {minutes === 0 ? 'now' : `${minutes} min ago`}
            </text>
          ))}
      </svg>
      {marked && (
        <div
          className="tooltip"
          style={
            x(marked.received_at) > width / 2
              ? { right: width - x(marked.received_at) + 10 }
              : { left: x(marked.received_at) + 10 }
          }
        >
          <strong>{text(marked)}</strong> {clock(marked.received_at)}
        </div>
      )}
    </div>
  )
}
