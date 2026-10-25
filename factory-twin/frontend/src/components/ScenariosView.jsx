import { useEffect, useState } from 'react'
import { api } from '../api.js'

const COLS = [
  ['name', 'Station', 'text', 'Display name'],
  ['machines', 'Machines', 'int', 'Identical machines in parallel'],
  ['proc_time_min', 'Cycle (min)', 'num', 'Mean processing time per part at 100% speed'],
  ['proc_cv', 'Cycle CV', 'num', 'Variability of processing time (std / mean)'],
  ['speed', 'Speed', 'num', 'Operator speed setting, 0.5 – 1.5'],
  ['mtbf_h', 'MTBF (h)', 'num', 'Mean running hours between failures for a new machine'],
  ['weibull_shape', 'Wear shape', 'num', 'Weibull shape: 1 = random failures, >1 = wear-out'],
  ['mttr_min', 'MTTR (min)', 'num', 'Mean repair time once a technician arrives'],
  ['repair_restoration', 'Repair keeps', 'num', 'Share of wear left after a repair (0 = as new, 1 = as before)'],
  ['pm_interval_h', 'PM every (h)', 'optnum', 'Preventive maintenance interval in running hours (blank = none)'],
  ['pm_duration_min', 'PM (min)', 'num', 'Duration of preventive maintenance'],
  ['power_idle_kw', 'Idle kW', 'num', 'Power when idle, blocked or stopped'],
  ['power_run_kw', 'Run kW', 'num', 'Power when running at 100% speed'],
  ['buffer_after', 'Buffer after', 'optint', 'Capacity of the buffer after this station (blank on the last station)'],
]

function parse(type, v) {
  if (type === 'text') return v
  if (v === '' || v == null) return type.startsWith('opt') ? null : ''
  return type.endsWith('int') ? parseInt(v, 10) : Number(v)
}

export default function ScenariosView({ scenarios, reload, notify, onRunLive }) {
  const [selId, setSelId] = useState(null)
  const [draft, setDraft] = useState(null)
  const sel = scenarios.find((s) => s.id === selId) || scenarios[0]

  useEffect(() => { if (sel) setDraft(structuredClone(sel.config)) }, [sel?.id, sel?.updated_at]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!sel || !draft) return <div className="panel empty">Loading scenarios…</div>
  const dirty = JSON.stringify(draft) !== JSON.stringify(sel.config)

  const setSt = (i, key, type, v) => setDraft((d) => {
    const n = structuredClone(d)
    n.stations[i][key] = parse(type, v)
    return n
  })
  const save = async (asNew) => {
    try {
      const cfg = asNew ? { ...draft, name: draft.name === sel.name ? `${draft.name} (copy)` : draft.name } : draft
      const r = asNew ? await api.createScenario(cfg) : await api.updateScenario(sel.id, cfg)
      await reload()
      setSelId(r.id)
      notify(asNew ? `Saved "${r.name}"` : 'Scenario updated')
    } catch (e) { notify(e.message, true) }
  }
  const remove = async () => {
    try { await api.deleteScenario(sel.id); setSelId(null); await reload(); notify('Scenario deleted') } catch (e) { notify(e.message, true) }
  }

  return (
    <div className="scenarios">
      <aside className="panel scenario-list">
        <h2>Scenarios</h2>
        <ul>
          {scenarios.map((s) => (
            <li key={s.id} className={s.id === sel.id ? 'active' : ''} onClick={() => setSelId(s.id)}>
              <div className="strong">{s.name} {s.builtin ? <span className="badge">built-in</span> : <span className="badge maint">custom</span>}</div>
              <div className="muted small">{s.description}</div>
            </li>
          ))}
        </ul>
      </aside>

      <section className="panel editor">
        <div className="panel-head">
          <h2>{sel.name}</h2>
          <div className="btn-row">
            <button className="btn" onClick={() => onRunLive(sel.id)}>▶ Run in live twin</button>
            {!sel.builtin && <button className="btn primary" disabled={!dirty} onClick={() => save(false)}>Save</button>}
            <button className={`btn ${sel.builtin ? 'primary' : ''}`} onClick={() => save(true)}>Save as new scenario</button>
            {!sel.builtin && <button className="btn danger-ghost" onClick={remove}>Delete</button>}
          </div>
        </div>
        {sel.builtin && <p className="muted small">Built-in scenarios are read-only. Edit the values and click “Save as new scenario”.</p>}

        <div className="form-grid">
          <label>Name<input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          <label>Orders per hour<input type="number" step="0.5" value={draft.arrival_rate_per_h}
            onChange={(e) => setDraft({ ...draft, arrival_rate_per_h: Number(e.target.value) })} /></label>
          <label>Technicians<input type="number" min="1" max="10" value={draft.technicians}
            onChange={(e) => setDraft({ ...draft, technicians: parseInt(e.target.value, 10) })} /></label>
          <label className="wide">Description<input value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} /></label>
        </div>

        <h3>Stations, in line order</h3>
        <div className="table-wrap">
          <table className="dense">
            <thead><tr>{COLS.map(([k, label, , help]) => <th key={k} title={help}>{label}</th>)}</tr></thead>
            <tbody>
              {draft.stations.map((st, i) => (
                <tr key={st.id}>
                  {COLS.map(([k, , type]) => (
                    <td key={k}>
                      <input value={st[k] ?? ''} type={type === 'text' ? 'text' : 'number'} step="any"
                        className={type === 'text' ? 'name-input' : 'num-input'}
                        disabled={k === 'buffer_after' && i === draft.stations.length - 1}
                        aria-label={`${st.name} ${k}`} onChange={(e) => setSt(i, k, type, e.target.value)} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">Hover a column header for its meaning. Times are in simulated minutes/hours; all values are validated by the backend.</p>
      </section>
    </div>
  )
}
