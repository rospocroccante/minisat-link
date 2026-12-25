export type Tone = 'good' | 'warning' | 'critical' | 'waiting' | 'unknown'

const SHAPES: Record<Tone, string> = {
  good: 'M4 8.5l2.6 2.6L12 5.5',
  warning: 'M8 4.2v4.6M8 11.4v.4',
  critical: 'M5 5l6 6M11 5l-6 6',
  waiting: 'M8 4.5V8l2.4 1.6',
  unknown: 'M6 6.2a2 2 0 1 1 2.9 1.8c-.6.3-.9.7-.9 1.4M8 11.6v.3',
}

/** Decorative: the word next to it says the same thing. */
export function Icon({ tone }: { tone: Tone }) {
  return (
    <svg className={`icon ${tone}`} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <circle cx="8" cy="8" r="7" />
      <path d={SHAPES[tone]} />
    </svg>
  )
}
