import { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt, pct } from '../api.js'
import { ChartTooltip, Legend } from './ui.jsx'
import { ExperimentHistory, ExperimentStatus, useExperiments } from './experiments.jsx'

const axis = { stroke: 'var(--muted)', fontSize: 11, tickLine: false }
const C = 'CUSUM (proposed)'
const T = '3-sigma threshold (baseline)'

function Result({ r }) {
  const s = r.scores
  const rows = [
    ['Detection rate (recall)', (d) => pct(d.recall), 'Share of injected faults caught on the right machine and signal', (a, b) => a.recall >= b.recall],
    ['Precision', (d) => pct(d.precision), 'Share of alarms that pointed at a real fault', (a, b) => a.precision >= b.precision],
    ['False alarms per day', (d) => fmt(d.false_alarms_per_day, 2), 'Alarms with no fault behind them, per 24 h of line operation', (a, b) => a.false_alarms_per_day <= b.false_alarms_per_day],
    ['Median detection delay', (d) => (d.median_delay_h == null ? '—' : `${fmt(d.median_delay_h, 2)} h`), 'Time from fault onset to first correct alarm', (a, b) => (a.median_delay_h ?? 1e9) <= (b.median_delay_h ?? 1e9)],
    ['Mean detection delay', (d) => (d.mean_delay_h == null ? '—' : `${fmt(d.mean_delay_h, 2)} h`), '', (a, b) => (a.mean_delay_h ?? 1e9) <= (b.mean_delay_h ?? 1e9)],
  ]
  const chart = [
    { metric: 'Recall %', [C]: s[C].recall * 100, [T]: s[T].recall * 100 },
    { metric: 'Precision %', [C]: s[C].precision * 100, [T]: s[T].precision * 100 },
  ]
  return (
    <div className="stack">
      <p className="muted small">
        {r.settings.runs} simulated runs of {r.settings.hours} h. In {s[C].anomalies} of them a hidden degradation
        (slowdown 8–25% or power +5–15%) was injected on a random machine at a random time; the other runs had no fault and
        test false alarms. Both detectors see exactly the same data and learn each machine’s normal behaviour from its first {r.settings.cusum.calibration_parts} parts.
      </p>
      <div className="two-col">
        <div className="panel inner">
          <table className="compare">
            <thead><tr><th>Metric</th><th><span className="swatch" style={{ background: 'var(--series-1)' }} />CUSUM <span className="muted small">(proposed)</span></th>
              <th><span className="swatch" style={{ background: 'var(--series-neutral)' }} />3σ threshold <span className="muted small">(baseline)</span></th></tr></thead>
            <tbody>
              {rows.map(([label, f, help, better]) => (
                <tr key={label}>
                  <td title={help}>{label}</td>
                  <td className={`num ${better(s[C], s[T]) ? 'win' : ''}`}>{f(s[C])}</td>
                  <td className={`num ${better(s[T], s[C]) ? 'win' : ''}`}>{f(s[T])}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Bold = better of the two. CUSUM: k = {r.settings.cusum.k}, h = {r.settings.cusum.h} (standardised units, log processing time).</p>
        </div>
        <div className="panel inner">
          <h3>Recall and precision <span className="muted small">(%)</span></h3>
          <ResponsiveContainer width="100%" height={220}>
            <BarChart data={chart} margin={{ top: 22, right: 8, bottom: 0, left: 0 }} barGap={2}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="metric" {...axis} />
              <YAxis {...axis} axisLine={false} width={36} domain={[0, 100]} />
              <Tooltip cursor={{ fill: 'var(--hover)' }} content={<ChartTooltip valueFormatter={(v) => fmt(v, 1)} />} />
              <Bar dataKey={C} name="CUSUM (proposed)" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={40}>
                <LabelList dataKey={C} position="top" formatter={(x) => fmt(x, 1)} className="bar-label-text" />
              </Bar>
              <Bar dataKey={T} name="3σ threshold (baseline)" fill="var(--series-neutral)" radius={[4, 4, 0, 0]} maxBarSize={40}>
                <LabelList dataKey={T} position="top" formatter={(x) => fmt(x, 1)} className="bar-label-text" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <Legend items={[{ label: 'CUSUM (proposed)', color: 'var(--series-1)' }, { label: '3σ threshold (baseline)', color: 'var(--series-neutral)' }]} />
        </div>
      </div>
      <div className="panel inner">
        <h3>Every test case</h3>
        <div className="table-wrap">
          <table className="dense">
            <thead><tr><th>Seed</th><th>Injected fault</th><th>Onset</th><th>CUSUM detected after</th><th>3σ detected after</th><th>CUSUM alarms</th><th>3σ alarms</th></tr></thead>
            <tbody>
              {r.cases.map((c) => (
                <tr key={c.seed}>
                  <td className="num">{c.seed}</td>
                  <td>{c.inject ? `${c.inject.machine} · ${c.inject.mode} +${Math.round(c.inject.magnitude * 100)}%` : <span className="muted">none (control run)</span>}</td>
                  <td className="num">{c.inject ? `${fmt(c.inject.onset_h, 1)} h` : '—'}</td>
                  <td className="num">{c.inject ? (c.first_alarm[C] == null ? <span className="badge critical">missed</span> : `${fmt(c.first_alarm[C], 2)} h`) : '—'}</td>
                  <td className="num">{c.inject ? (c.first_alarm[T] == null ? <span className="badge critical">missed</span> : `${fmt(c.first_alarm[T], 2)} h`) : '—'}</td>
                  <td className="num">{c.alarms[C]}</td>
                  <td className="num">{c.alarms[T]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

export default function AnomalyLab({ scenarios, onExperiment, notify }) {
  const ex = useExperiments('anomaly_eval', onExperiment)
  const [sid, setSid] = useState('')
  const [runs, setRuns] = useState(40)
  const [hours, setHours] = useState(48)
  useEffect(() => { if (!sid && scenarios.length) setSid(String(scenarios.find((s) => s.key === 'baseline')?.id || scenarios[0].id)) }, [scenarios, sid])
  const submit = async (e) => {
    e.preventDefault()
    try { ex.submitted(await api.runAnomalyEval({ scenario_id: Number(sid), runs: Number(runs), hours: Number(hours) })) } catch (err) { notify(err.message, true) }
  }
  return (
    <div className="exp-layout">
      <aside className="panel exp-side">
        <h2>Anomaly lab</h2>
        <p className="muted small">Benchmarks the twin’s condition monitoring (CUSUM) against a classic 3-sigma alarm on labelled, simulated faults.</p>
        <form onSubmit={submit} className="exp-form">
          <label>Line
            <select value={sid} onChange={(e) => setSid(e.target.value)}>
              {scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <div className="row2">
            <label>Test runs<input type="number" min="4" max="200" value={runs} onChange={(e) => setRuns(e.target.value)} /></label>
            <label>Hours per run<input type="number" min="24" max="240" value={hours} onChange={(e) => setHours(e.target.value)} /></label>
          </div>
          <button className="btn primary">Run benchmark</button>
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
