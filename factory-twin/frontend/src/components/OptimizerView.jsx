import { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt, pct } from '../api.js'
import { ChartTooltip, StatTile } from './ui.jsx'
import { ExperimentHistory, ExperimentStatus, useExperiments } from './experiments.jsx'

const axis = { stroke: 'var(--muted)', fontSize: 11, tickLine: false }

function Result({ r, stationNames, onSave }) {
  const v = r.bottleneck_validation
  const name = (sid) => stationNames[sid] || sid || '—'
  const bars = [{ label: 'Baseline', cap: r.baseline_capacity.mean, ci: r.baseline_capacity.ci95 },
    ...r.steps.map((s) => ({ label: `Step ${s.step}`, cap: s.capacity_after.mean, ci: s.capacity_after.ci95, detail: s.label }))]
  const agree = (m) => m === v.what_if_ground_truth
  return (
    <div className="stack">
      <section className="stats">
        <StatTile label="Capacity before" value={fmt(r.baseline_capacity.mean, 2)} unit="parts/h" sub={`±${fmt(r.baseline_capacity.ci95, 2)} (95% CI)`} />
        <StatTile label="Capacity after" value={fmt(r.final_capacity.mean, 2)} unit="parts/h" sub={`±${fmt(r.final_capacity.ci95, 2)} (95% CI)`} />
        <StatTile label="Gain vs baseline" value={`${r.total_gain.pct >= 0 ? '+' : ''}${fmt(r.total_gain.pct, 1)}%`}
          sub={`${r.total_gain.diff >= 0 ? '+' : ''}${fmt(r.total_gain.diff, 2)} ±${fmt(r.total_gain.ci95, 2)} parts/h`} tone={r.total_gain.significant ? 'good' : ''} />
        <StatTile label="Investment" value={`${fmt(r.spent_k, 0)} k€`} sub={`budget ${fmt(r.settings.budget_k, 0)} k€`} />
      </section>

      <div className="two-col">
        <div className="panel inner">
          <h3>Capacity after each improvement</h3>
          <ResponsiveContainer width="100%" height={230}>
            <BarChart data={bars} margin={{ top: 22, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="var(--grid)" vertical={false} />
              <XAxis dataKey="label" {...axis} />
              <YAxis {...axis} axisLine={false} width={36} domain={[(min) => Math.floor(min * 0.9), 'auto']} />
              <Tooltip cursor={{ fill: 'var(--hover)' }} content={<ChartTooltip valueFormatter={(val, p) => `${fmt(val, 2)} ±${fmt(p.payload.ci, 2)} parts/h`} />} />
              <Bar dataKey="cap" name="Capacity" radius={[4, 4, 0, 0]} maxBarSize={56}>
                {bars.map((b, i) => <Cell key={i} fill={i === 0 ? 'var(--series-neutral)' : 'var(--series-1)'} />)}
                <LabelList dataKey="cap" position="top" formatter={(x) => fmt(x, 1)} className="bar-label-text" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
        <div className="panel inner">
          <h3>Is the bottleneck detection right?</h3>
          <p className="muted small">The what-if result (which station gains most from extra capacity) is the ground truth.</p>
          <table className="dense">
            <tbody>
              <tr><td>Active-period method <span className="muted small">(used by the twin)</span></td><td className="strong">{name(v.active_period_method)}</td>
                <td>{agree(v.active_period_method) ? <span className="badge good">✓ agrees</span> : <span className="badge critical">✕ differs</span>}</td></tr>
              <tr><td>Highest utilisation <span className="muted small">(naive rule)</span></td><td className="strong">{name(v.naive_utilization_method)}</td>
                <td>{agree(v.naive_utilization_method) ? <span className="badge good">✓ agrees</span> : <span className="badge critical">✕ differs</span>}</td></tr>
              <tr><td>What-if simulation</td><td className="strong">{name(v.what_if_ground_truth)}</td><td /></tr>
            </tbody>
          </table>
          <table className="dense small-table">
            <thead><tr><th>Station</th><th>Bottleneck share</th><th>Utilisation</th><th>Starved</th><th>Blocked</th></tr></thead>
            <tbody>
              {Object.entries(v.station_stats).map(([sid, s]) => (
                <tr key={sid}><td>{s.name}</td><td className="num">{pct(s.bottleneck_share)}</td><td className="num">{pct(s.utilization)}</td>
                  <td className="num">{pct(s.starved)}</td><td className="num">{pct(s.blocked)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel inner">
        <div className="panel-head">
          <h3>Recommended plan</h3>
          {r.steps.length > 0 && <button className="btn" onClick={onSave}>Save optimised line as a scenario</button>}
        </div>
        {r.steps.length ? (
          <ol className="plan">
            {r.steps.map((s) => (
              <li key={s.step}>
                <b>{s.label}</b> <span className="muted">· {fmt(s.cost_k, 0)} k€</span>
                <div className="small">+{fmt(s.gain_per_h, 2)} ±{fmt(s.ci95, 2)} parts/h ({fmt(s.gain_pct, 1)}%) → capacity {fmt(s.capacity_after.mean, 2)} parts/h.
                  Bottleneck is now <b>{name(s.bottleneck_after)}</b>.</div>
              </li>
            ))}
          </ol>
        ) : <p className="muted">No improvement option gave a statistically significant gain within the budget.</p>}
      </div>

      <div className="panel inner">
        <h3>All options evaluated against the baseline <span className="muted small">(round 1, ranked by gain per 100 k€)</span></h3>
        <div className="table-wrap">
          <table className="dense">
            <thead><tr><th>Option</th><th>Cost</th><th>Capacity gain</th><th>Gain per 100 k€</th><th>Significant</th></tr></thead>
            <tbody>
              {r.options_first_round.map((o) => (
                <tr key={o.key}>
                  <td>{o.label}</td>
                  <td className="num">{fmt(o.cost_k, 0)} k€</td>
                  <td className="num">{o.gain_per_h >= 0 ? '+' : ''}{fmt(o.gain_per_h, 2)} <span className="muted">±{fmt(o.ci95, 2)}</span></td>
                  <td className="num">{fmt(o.gain_per_100k, 2)}</td>
                  <td>{o.significant ? <span className="badge good">yes</span> : <span className="badge">no</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">Costs are indicative assumptions ({Object.entries(r.settings.costs).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v} k€`).join(', ')}).
          Capacity is measured with unlimited orders, {r.settings.reps} paired replications × {r.settings.hours} h.</p>
      </div>
    </div>
  )
}

export default function OptimizerView({ scenarios, onExperiment, notify, reloadScenarios }) {
  const ex = useExperiments('optimize', onExperiment)
  const [sid, setSid] = useState('')
  const [budget, setBudget] = useState(250)
  const [reps, setReps] = useState(5)
  const [steps, setSteps] = useState(4)
  useEffect(() => { if (!sid && scenarios.length) setSid(String(scenarios.find((s) => s.key === 'baseline')?.id || scenarios[0].id)) }, [scenarios, sid])

  const submit = async (e) => {
    e.preventDefault()
    try { ex.submitted(await api.runOptimize({ scenario_id: Number(sid), budget_k: Number(budget), reps: Number(reps), max_steps: Number(steps) })) } catch (err) { notify(err.message, true) }
  }
  const r = ex.detail?.status === 'done' ? ex.detail.result : null
  const stationNames = r ? Object.fromEntries(Object.entries(r.bottleneck_validation.station_stats).map(([k, v]) => [k, v.name])) : {}
  const save = async () => {
    try {
      const cfg = { ...r.final_config, name: `${r.final_config.name} (optimised #${ex.detail.id})`,
        description: `Optimiser plan: ${r.steps.map((s) => s.label).join('; ')}` }
      await api.createScenario(cfg)
      await reloadScenarios()
      notify('Saved as a new scenario: you can now run it live or compare it')
    } catch (err) { notify(err.message, true) }
  }

  return (
    <div className="exp-layout">
      <aside className="panel exp-side">
        <h2>Bottleneck optimizer</h2>
        <p className="muted small">Tries every improvement option with what-if simulations, keeps the best gain per euro, repeats until the budget is used.</p>
        <form onSubmit={submit} className="exp-form">
          <label>Line to optimise
            <select value={sid} onChange={(e) => setSid(e.target.value)}>
              {scenarios.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <div className="row2">
            <label>Budget (k€)<input type="number" min="10" max="5000" value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
            <label>Max steps<input type="number" min="1" max="8" value={steps} onChange={(e) => setSteps(e.target.value)} /></label>
          </div>
          <label>Replications per option<input type="number" min="2" max="20" value={reps} onChange={(e) => setReps(e.target.value)} /></label>
          <button className="btn primary">Run optimizer</button>
          <p className="muted small">Takes about a minute: each step runs ~20 options × replications.</p>
        </form>
        <ExperimentHistory list={ex.list} selectedId={ex.selectedId} onSelect={ex.setSelectedId}
          onDelete={async (id) => { await api.deleteExperiment(id); ex.reload() }} />
      </aside>
      <section className="panel exp-main">
        {ex.detail && <h2>{ex.detail.title}</h2>}
        <ExperimentStatus detail={ex.detail} />
        {r && <Result r={r} stationNames={stationNames} onSave={save} />}
      </section>
    </div>
  )
}
