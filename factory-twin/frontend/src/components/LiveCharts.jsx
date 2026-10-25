import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { SERIES, api, fmt, pct, simClock } from '../api.js'
import { ChartTooltip, Legend } from './ui.jsx'

const VIEWS = [['throughput', 'Throughput'], ['queues', 'Queues'], ['energy', 'Power'], ['availability', 'Availability']]
const axis = { stroke: 'var(--muted)', fontSize: 11, tickLine: false }

export default function LiveCharts({ runId, state, config }) {
  const [rows, setRows] = useState([])
  const [view, setView] = useState('throughput')

  useEffect(() => {
    let alive = true
    const load = () => api.liveHistory().then((r) => alive && setRows(r)).catch(() => {})
    setRows([])
    load()
    const t = setInterval(load, 3000)
    return () => { alive = false; clearInterval(t) }
  }, [runId])

  const bufferIds = state.buffers.map((b) => b.id)
  const machineIds = state.machines.map((m) => m.id)
  const data = useMemo(() => rows.map((r, i) => {
    const prev = rows[i - 1]
    const kw = prev ? (r.energy_kwh - prev.energy_kwh) / ((r.sim_t - prev.sim_t) / 60) : null
    return { t: r.sim_t, throughput: r.throughput_h, wip: r.wip, kw, ...r.queues,
      ...Object.fromEntries(Object.entries(r.availability).map(([k, v]) => [`av_${k}`, v * 100])) }
  }), [rows])

  const bufName = (id) => (id === 'backlog' ? 'Orders waiting' : `After ${config.stations.find((s) => `after_${s.id}` === id)?.name}`)
  let lines = []
  let unit = ''
  let ref = null
  if (view === 'throughput') { lines = [{ key: 'throughput', name: 'Parts shipped in the last hour', color: SERIES[0] }]; unit = 'parts/h'; ref = state.kpis.arrival_rate_per_h }
  if (view === 'queues') { lines = bufferIds.map((b, i) => ({ key: b, name: bufName(b), color: SERIES[i % SERIES.length] })); unit = 'parts' }
  if (view === 'energy') { lines = [{ key: 'kw', name: 'Line power', color: SERIES[0] }]; unit = 'kW' }
  if (view === 'availability') { lines = machineIds.map((m, i) => ({ key: `av_${m}`, name: m, color: SERIES[i % SERIES.length] })); unit = '%' }

  const shares = state.bottleneck?.shares || {}

  return (
    <section className="panel charts">
      <div className="panel-head">
        <h2>History</h2>
        <div className="seg" role="tablist">
          {VIEWS.map(([k, l]) => <button key={k} role="tab" aria-selected={view === k} className={view === k ? 'on' : ''} onClick={() => setView(k)}>{l}</button>)}
        </div>
      </div>
      <div className="charts-grid">
        <div>
          {data.length < 3 ? <div className="empty chart-empty">Collecting history (one point every 10 simulated minutes)…</div> : (
            <>
              <ResponsiveContainer width="100%" height={240}>
                <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                  <CartesianGrid stroke="var(--grid)" vertical={false} />
                  <XAxis dataKey="t" type="number" domain={['dataMin', 'dataMax']} {...axis}
                    tickFormatter={(t) => `${Math.round(t / 60)}h`} minTickGap={40} />
                  <YAxis {...axis} axisLine={false} width={44} domain={view === 'availability' ? ['auto', 100] : [0, 'auto']} />
                  <Tooltip content={<ChartTooltip labelFormatter={simClock} valueFormatter={(v) => `${fmt(v, unit === '%' ? 1 : unit === 'kW' ? 1 : 0)} ${unit}`} />}
                    cursor={{ stroke: 'var(--muted)', strokeDasharray: '3 3' }} />
                  {ref != null && <ReferenceLine y={ref} stroke="var(--muted)" strokeDasharray="4 4"
                    label={{ value: `demand ${ref}/h`, position: 'insideTopRight', fill: 'var(--muted)', fontSize: 11 }} />}
                  {lines.map((l) => <Line key={l.key} dataKey={l.key} name={l.name} stroke={l.color} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />)}
                </LineChart>
              </ResponsiveContainer>
              {lines.length > 1 && <Legend items={lines.map((l) => ({ label: l.name, color: l.color }))} />}
            </>
          )}
        </div>
        <div className="bn-panel">
          <h3>Bottleneck, last 8 h</h3>
          <p className="muted small">Share of time each station limited the line (active-period method).</p>
          {config.stations.map((s) => (
            <div key={s.id} className="bar-row" title={`${s.name}: ${pct(shares[s.id] || 0, 1)}`}>
              <span className="bar-label">{s.name}</span>
              <div className="bar-track"><div className="bar-fill" style={{ width: `${(shares[s.id] || 0) * 100}%` }} /></div>
              <span className="bar-value">{pct(shares[s.id] || 0)}</span>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
