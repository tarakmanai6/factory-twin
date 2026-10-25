import { useEffect, useState } from 'react'
import { api, fmt, pct, simClock } from '../api.js'
import LineDiagram from './LineDiagram.jsx'
import MachinePanel from './MachinePanel.jsx'
import LiveCharts from './LiveCharts.jsx'
import EventLog from './EventLog.jsx'
import { StatTile } from './ui.jsx'

export default function LiveView({ layout, state, events, scenarios, notify }) {
  const [selected, setSelected] = useState(null)
  const [scenarioId, setScenarioId] = useState('')
  const [seed, setSeed] = useState(1)
  const [rate, setRate] = useState('')

  useEffect(() => {
    if (layout && scenarios.length) {
      const s = scenarios.find((x) => x.name === layout.scenario)
      if (s) setScenarioId(String(s.id))
      setSeed(layout.seed)
    }
  }, [layout, scenarios])

  if (!state || !layout?.config) return <div className="panel empty">Connecting to the simulation…</div>

  const k = state.kpis
  const machine = state.machines.find((m) => m.id === selected)
  const control = async (action, value) => {
    try { await api.liveControl(action, value) } catch (e) { notify(e.message, true) }
  }
  const restart = async () => {
    try {
      await api.liveStart(Number(scenarioId), Number(seed))
      setSelected(null)
      notify('Simulation restarted')
    } catch (e) { notify(e.message, true) }
  }

  return (
    <div className="live">
      <section className="controls panel">
        <div className="clock">
          <div className="clock-time">{simClock(state.t)}</div>
          <div className="muted small">Scenario <b>{layout.scenario}</b> · seed {layout.seed} · run #{state.run_id}</div>
        </div>
        <div className="control-group">
          <button className="btn primary" onClick={() => control(state.paused ? 'resume' : 'pause')}>
            {state.paused ? '▶ Resume' : '❚❚ Pause'}
          </button>
          <div className="seg" role="group" aria-label="Simulation speed">
            {layout.speeds.map((s) => (
              <button key={s} className={state.speed === s ? 'on' : ''} onClick={() => control('speed', s)}
                title={`${s} simulated minute(s) per real second`}>
                {s < 1 ? '½' : s}×
              </button>
            ))}
          </div>
          <span className="muted small">sim-min / second</span>
        </div>
        <form className="control-group" onSubmit={(e) => { e.preventDefault(); if (rate) control('arrival_rate', Number(rate)) }}>
          <label className="inline">
            <span className="muted small">Orders/h</span>
            <input type="number" min="1" max="100" step="1" value={rate} placeholder={fmt(k.arrival_rate_per_h, 0)}
              onChange={(e) => setRate(e.target.value)} style={{ width: 70 }} />
          </label>
          <button className="btn" disabled={!rate}>Set</button>
        </form>
        <div className="control-group">
          <select value={scenarioId} onChange={(e) => setScenarioId(e.target.value)} aria-label="Scenario">
            {scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <label className="inline"><span className="muted small">Seed</span>
            <input type="number" value={seed} onChange={(e) => setSeed(e.target.value)} style={{ width: 70 }} /></label>
          <button className="btn" onClick={restart}>Restart</button>
        </div>
      </section>

      <section className="stats">
        <StatTile label="Parts shipped" value={fmt(k.completed, 0)} />
        <StatTile label="Throughput, last hour" value={fmt(k.throughput_last_h, 0)} unit="parts/h"
          sub={`avg ${fmt(k.throughput_avg_h)} · demand ${fmt(k.arrival_rate_per_h, 0)}`} />
        <StatTile label="Lead time" value={fmt(k.lead_time_mean_min, 0)} unit="min" sub="order to shipment" />
        <StatTile label="Work in progress" value={fmt(k.wip, 0)} unit="parts" sub={`${k.backlog} waiting to start`} />
        <StatTile label="Availability" value={pct(k.availability, 1)} sub="avg. across machines" />
        <StatTile label="Energy per part" value={fmt(k.energy_per_part_kwh, 2)} unit="kWh" sub={`${fmt(k.energy_kwh, 0)} kWh total`} />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Production line</h2>
          <span className="muted small">Click a machine to control it · technicians busy {state.technicians_busy}/{state.technicians}</span>
        </div>
        <LineDiagram config={layout.config} state={state} selected={selected} onSelect={setSelected} />
      </section>

      <div className={`live-grid ${machine ? 'with-panel' : ''}`}>
        <div className="stack">
          <LiveCharts runId={state.run_id} state={state} config={layout.config} />
          <EventLog events={events} machines={state.machines} onSelect={setSelected} />
        </div>
        {machine && <MachinePanel machine={machine} onClose={() => setSelected(null)} notify={notify} />}
      </div>
    </div>
  )
}
