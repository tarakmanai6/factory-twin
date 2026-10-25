import { useState } from 'react'
import { simClock } from '../api.js'

const KINDS = { failure: 'Breakdown', repaired: 'Repaired', maintenance: 'Maintenance', stopped: 'Stopped',
  operator: 'Operator', anomaly: 'Anomaly' }
const TONE = { failure: 'critical', anomaly: 'warning', repaired: 'good', maintenance: 'maint', stopped: '', operator: '' }

export default function EventLog({ events, machines, onSelect }) {
  const [filter, setFilter] = useState('')
  const names = Object.fromEntries(machines.map((m) => [m.id, m.name]))
  const rows = events.filter((e) => !filter || e.kind === filter)
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Event log</h2>
        <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter events">
          <option value="">All events</option>
          {Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <ul className="events">
        {rows.slice(0, 80).map((e, i) => (
          <li key={`${e.t}-${i}`} className={e.kind === 'anomaly' ? 'hl' : ''} onClick={() => e.machine && onSelect(e.machine)}>
            <span className="mono muted">{simClock(e.t)}</span>
            <span className={`badge ${TONE[e.kind] || ''}`}>{KINDS[e.kind] || e.kind}</span>
            <span className="grow">{e.kind !== 'operator' && e.kind !== 'anomaly' && e.machine && <b>{names[e.machine] || e.machine}: </b>}{e.message}</span>
          </li>
        ))}
        {!rows.length && <li className="empty">No events yet.</li>}
      </ul>
    </section>
  )
}
