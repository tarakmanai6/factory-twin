import { useEffect, useState } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { SERIES, STATE, STATE_ORDER, api, fmt, pct } from '../api.js'
import { ChartTooltip, Delta, Legend } from './ui.jsx'
import { ExperimentHistory, ExperimentStatus, useExperiments } from './experiments.jsx'

const METRIC_DIGITS = { throughput_per_h: 2, lead_time_mean_min: 1, lead_time_p95_min: 1, wip_avg: 1,
  energy_per_part_kwh: 3, line_availability: 1, failures: 1 }
const axis = { stroke: 'var(--muted)', fontSize: 11, tickLine: false }

function StateBars({ scenario }) {
  const machines = Object.entries(scenario.summary.machines)
  return (
    <div className="state-bars">
      {machines.map(([id, m]) => (
        <div key={id} className="state-row">
          <span className="bar-label" title={m.name}>{id}</span>
          <div className="stacked">
            {STATE_ORDER.map((s) => m.state_share[s] > 0.003 && (
              <div key={s} style={{ width: `${m.state_share[s] * 100}%`, background: STATE[s].color }}
                title={`${m.name}: ${STATE[s].label} ${pct(m.state_share[s], 1)}`} />
            ))}
          </div>
          <span className="bar-value">{pct(m.utilization)}</span>
        </div>
      ))}
    </div>
  )
}

function Result({ r }) {
  const sc = r.scenarios
  const metrics = r.metrics
  const series = []
  const n = Math.max(...sc.map((s) => s.series.length))
  for (let i = 0; i < n; i++) {
    const row = { t: sc[0].series[i]?.t }
    sc.forEach((s, k) => { row[`s${k}`] = s.series[i]?.throughput_h })
    series.push(row)
  }
  return (
    <div className="stack">
      <p className="muted small">
        {r.settings.reps} replications × {r.settings.hours} h after {r.settings.warmup_h} h warm-up, seeds {r.settings.seeds.join(', ')}
        {r.settings.saturated ? ' · capacity mode (unlimited orders)' : ''}. Every scenario uses the same seeds (common random numbers),
        so differences come from the change, not from luck. ± = 95% confidence interval; “n.s.” = not significant.
      </p>
      <div className="table-wrap">
        <table className="compare">
          <thead>
            <tr><th>Metric</th>{sc.map((s, i) => (
              <th key={i}><span className="swatch" style={{ background: SERIES[i % SERIES.length] }} />{s.name}{i === 0 && <span className="muted"> (baseline)</span>}</th>
            ))}</tr>
          </thead>
          <tbody>
            {Object.keys(METRIC_DIGITS).filter((k) => metrics[k]).map((k) => [k, metrics[k]]).map(([k, m]) => (
              <tr key={k}>
                <td>{m.label} <span className="muted small">{m.unit}</span></td>
                {sc.map((s, i) => (
                  <td key={i} className="num">
                    <div>{fmt(s.summary[k].mean, METRIC_DIGITS[k])}<span className="muted small"> ±{fmt(s.summary[k].ci95, METRIC_DIGITS[k])}</span></div>
                    {i > 0 && <Delta d={s.vs_baseline[k]} unit="" digits={METRIC_DIGITS[k]} />}
                  </td>
                ))}
              </tr>
            ))}
            <tr>
              <td>Main bottleneck <span className="muted small">active-period</span></td>
              {sc.map((s, i) => {
                const b = s.summary.bottlenecks[s.summary.bottleneck]
                return <td key={i}>{b.name} <span className="muted small">{pct(b.bottleneck_share)}</span></td>
              })}
            </tr>
          </tbody>
        </table>
      </div>

      <div className="two-col">
        <div className="panel inner">
          <h3>Throughput over time <span className="muted small">(replication 1, rolling hour)</span></h3>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={series} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="t" type="number" domain={['dataMin', 'dataMax']} {...axis} tickFormatter={(t) => `${Math.round(t / 60)}h`} minTickGap={40} />
              <YAxis {...axis} axisLine={false} width={36} />
              <Tooltip content={<ChartTooltip labelFormatter={(t) => `${fmt(t / 60, 1)} h`} valueFormatter={(v) => `${v} parts/h`} />} />
              {sc.map((s, i) => <Line key={i} dataKey={`s${i}`} name={s.name} stroke={SERIES[i % SERIES.length]} strokeWidth={2} dot={false} isAnimationActive={false} />)}
            </LineChart>
          </ResponsiveContainer>
          <Legend items={sc.map((s, i) => ({ label: s.name, color: SERIES[i % SERIES.length] }))} />
        </div>
        <div className="panel inner">
          <h3>Where machine time goes <span className="muted small">(utilisation on the right)</span></h3>
          {sc.map((s, i) => (
            <div key={i} className="state-block">
              <div className="strong small"><span className="swatch" style={{ background: SERIES[i % SERIES.length] }} />{s.name}</div>
              <StateBars scenario={s} />
            </div>
          ))}
          <Legend items={STATE_ORDER.map((k) => ({ label: STATE[k].label, color: STATE[k].color }))} />
        </div>
      </div>
    </div>
  )
}

export default function CompareView({ scenarios, onExperiment, notify }) {
  const ex = useExperiments('compare', onExperiment)
  const [baseline, setBaseline] = useState('')
  const [cands, setCands] = useState([])
  const [reps, setReps] = useState(5)
  const [hours, setHours] = useState(72)
  const [saturated, setSaturated] = useState(false)

  useEffect(() => {
    if (!baseline && scenarios.length) setBaseline(String(scenarios.find((s) => s.key === 'baseline')?.id || scenarios[0].id))
  }, [scenarios, baseline])

  const submit = async (e) => {
    e.preventDefault()
    try {
      const row = await api.runCompare({ baseline_id: Number(baseline), candidate_ids: cands.map(Number), reps: Number(reps), hours: Number(hours), saturated })
      ex.submitted(row)
    } catch (err) { notify(err.message, true) }
  }
  const toggle = (id) => setCands((c) => (c.includes(id) ? c.filter((x) => x !== id) : c.length < 6 ? [...c, id] : c))

  return (
    <div className="exp-layout">
      <aside className="panel exp-side">
        <h2>Compare scenarios</h2>
        <form onSubmit={submit} className="exp-form">
          <label>Baseline
            <select value={baseline} onChange={(e) => setBaseline(e.target.value)}>
              {scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <fieldset>
            <legend>Compare against (up to 6)</legend>
            {scenarios.filter((s) => String(s.id) !== baseline).map((s) => (
              <label key={s.id} className="check"><input type="checkbox" checked={cands.includes(s.id)} onChange={() => toggle(s.id)} /> {s.name}</label>
            ))}
          </fieldset>
          <div className="row2">
            <label>Replications<input type="number" min="2" max="30" value={reps} onChange={(e) => setReps(e.target.value)} /></label>
            <label>Hours per run<input type="number" min="8" max="720" value={hours} onChange={(e) => setHours(e.target.value)} /></label>
          </div>
          <label className="check"><input type="checkbox" checked={saturated} onChange={(e) => setSaturated(e.target.checked)} /> Capacity mode (unlimited orders)</label>
          <button className="btn primary" disabled={!cands.length}>Run comparison</button>
        </form>
        <ExperimentHistory list={ex.list} selectedId={ex.selectedId} onSelect={ex.setSelectedId}
          onDelete={async (id) => { await api.deleteExperiment(id); ex.reload() }} />
      </aside>
      <section className="panel exp-main">
        {ex.detail && <h2>{ex.detail.title}</h2>}
        <ExperimentStatus detail={ex.detail} />
        {ex.detail?.status === 'done' && <Result r={ex.detail.result} />}
      </section>
    </div>
  )
}
