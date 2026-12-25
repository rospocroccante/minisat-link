import { useEffect, useState } from 'react'

import { apply, type Command, type Station, type StationEvent } from './station.ts'

const RECONNECT_MS = 1000

/** Follows the ground station. Each connection starts with the whole state, so a reconnection needs no special care. */
export function useStation(): { station: Station | null; connected: boolean; now: number } {
  const [station, setStation] = useState<Station | null>(null)
  const [connected, setConnected] = useState(false)
  const [clockOffset, setClockOffset] = useState(0) // the browser may run on a machine with another clock
  const [now, setNow] = useState(() => Date.now() / 1000)

  useEffect(() => {
    let socket: WebSocket
    let retry: ReturnType<typeof setTimeout> | undefined
    let closing = false

    const connect = () => {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/events`)
      socket.onmessage = (message: MessageEvent<string>) => {
        const event = JSON.parse(message.data) as StationEvent
        if (event.type === 'state') {
          setClockOffset(event.data.time - Date.now() / 1000)
          setConnected(true)
        }
        setStation((current) => apply(current, event))
      }
      socket.onclose = () => {
        setConnected(false)
        if (!closing) retry = setTimeout(connect, RECONNECT_MS)
      }
    }
    connect()
    return () => {
      closing = true
      clearTimeout(retry)
      socket.close()
    }
  }, [])

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 500)
    return () => clearInterval(timer)
  }, [])

  return { station, connected, now: now + clockOffset }
}

/** Sends a command. The returned text says why the ground station refused it, or is null. */
export async function sendCommand(name: Command['name'], value: Command['value'] = null): Promise<string | null> {
  try {
    const response = await fetch('/api/commands', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, value }),
    })
    if (response.ok) return null
    const { detail } = (await response.json()) as { detail: unknown }
    return typeof detail === 'string' ? detail : `refused by the ground station (${response.status})`
  } catch {
    return 'the ground station does not answer'
  }
}
