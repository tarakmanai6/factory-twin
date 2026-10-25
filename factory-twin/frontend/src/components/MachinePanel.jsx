import { useEffect, useState } from 'react'
import { STATE, api, fmt, pct } from '../api.js'

function HealthBar({ label, h }) {
  const score = Math.min(h?.score || 0, 1.2)
  const tone = score >= 1 ? 'bad' : score >= 0.5 ? 'warn' : 'ok'
  return (
    <div className="health">
      <div className="health-head">
        <span>{label}</span>
        <span className="muted small">{h ? `${h.shift_pct > 0 ? '+' : ''}${fmt(h.shift_pct)}% vs normal` : 'calibrating…'}</span>
      </div>
      <div className="health-track" title="CUSUM score: 100% = alarm threshold">
        <div className={`health-fill ${tone}`} style={{ width: `${(score / 1.2) * 100}%` }} />
        <div className="health-threshold" style={{ left: `${(1 / 1.2) * 100}%` }} />
      </div>
    </div>
  )
}

export default function MachinePanel({ machine: m, onClose, notify }) {
  const [speed, setSpeed] = useState(m.speed)
  const [mode, setMode] = useState('slowdown')
  const [mag, setMag] = useState(15)
  useEffect(() => setSpeed(m.speed), [m.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (body) => {
    try {
      const r = await api.machineAction(m.id, body)
      notify(r.message)
    } catch (e) { notify(e.message, true) }
  }
  const s = STATE[m.state]

  return (
    <aside className="panel machine-panel">
      <div className="panel-head">
        <div>
          <h2>{m.name}</h2>
          <div className="muted small mono">{m.id}</div>
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="Close">✕</button>
      </div>
      <div className="state-chip" style={{ '--c': s.color }}>{s.icon} {s.label}</div>

      <dl className="facts">
        <div><dt>Parts processed</dt><dd>{m.jobs}</dd></div>
        <div><dt>Availability</dt><dd>{pct(m.availability, 1)}</dd></div>
        <div><dt>Breakdowns</dt><dd>{m.failures}</dd></div>
        <div><dt>Wear since maintenance</dt><dd>{fmt(m.age_h)} h</dd></div>
        <div><dt>Power now</dt><dd>{m.power_kw} kW</dd></div>
        <div><dt>Energy used</dt><dd>{fmt(m.energy_kwh, 0)} kWh</dd></div>
      </dl>

      <h3>Condition monitoring</h3>
      <HealthBar label="Processing time" h={m.health?.proc_time} />
      <HealthBar label="Power draw" h={m.health?.power} />

      <h3>Operator controls</h3>
      <div className="btn-row">
        {m.stop_requested || m.state === 'stopped'
          ? <button className="btn primary" onClick={() => act({ action: 'start' })}>▶ Start</button>
          : <button className="btn" onClick={() => act({ action: 'stop' })}>■ Stop</button>}
        <button className="btn" onClick={() => act({ action: 'maintenance' })} disabled={m.pm_requested}>⚙ Schedule maintenance</button>
      </div>
      <form className="speed" onSubmit={(e) => { e.preventDefault(); act({ action: 'speed', value: Number(speed) }) }}>
        <label htmlFor="speed">Production speed <b>{pct(speed)}</b></label>
        <input id="speed" type="range" min="0.5" max="1.5" step="0.05" value={speed} onChange={(e) => setSpeed(e.target.value)} />
        <button className="btn" disabled={Number(speed) === m.speed}>Apply</button>
        <p className="muted small">Faster = shorter cycle time, but wear grows with speed² and power with speed^1.5.</p>
      </form>

      <h3>Fault injection <span className="muted small">(testing)</span></h3>
      <div className="btn-row">
        <button className="btn danger-ghost" onClick={() => act({ action: 'fail' })} disabled={m.state === 'failed'}>✕ Inject breakdown</button>
      </div>
      <div className="inject">
        <select value={mode} onChange={(e) => setMode(e.target.value)} aria-label="Degradation type">
          <option value="slowdown">Hidden slowdown</option>
          <option value="power">Hidden power increase</option>
        </select>
        <label className="inline"><input type="number" min="1" max="100" value={mag} onChange={(e) => setMag(e.target.value)} style={{ width: 64 }} /> %</label>
        <button className="btn" onClick={() => act({ action: 'degrade', mode, magnitude: Number(mag) / 100 })}>Inject</button>
        {m.degraded && <button className="btn" onClick={() => act({ action: 'clear_degradation' })}>Fix</button>}
      </div>
      <p className="muted small">
        A hidden degradation is not shown anywhere in the UI. Watch whether the condition monitoring finds it
        (usually within an hour or two of simulated time).
        {!m.health?.proc_time && ' The detector is still calibrating on this machine: inject after it has learned normal behaviour.'}
      </p>
    </aside>
  )
}
