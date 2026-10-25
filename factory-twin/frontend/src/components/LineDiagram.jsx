import { STATE, STATE_ORDER, pct } from '../api.js'
import { Legend } from './ui.jsx'

const MW = 168, MH = 104, MGAP = 12, BW = 58, END_W = 96, GAP = 26, TOP = 48

function Tank({ x, y, h, label, len, capacity, sub }) {
  const fill = capacity ? Math.min(1, len / capacity) : Math.min(1, len / 40)
  const full = capacity && len >= capacity
  return (
    <g>
      <text x={x + BW / 2} y={y - 8} textAnchor="middle" className="svg-muted">{label}</text>
      <rect x={x + 10} y={y} width={BW - 20} height={h} rx={6} className="tank" />
      <rect x={x + 12} y={y + 2 + (h - 4) * (1 - fill)} width={BW - 24} height={(h - 4) * fill} rx={4}
        className={`tank-fill ${full ? 'full' : ''}`} />
      <text x={x + BW / 2} y={y + h + 18} textAnchor="middle" className="svg-strong">{len}{capacity ? `/${capacity}` : ''}</text>
      {sub && <text x={x + BW / 2} y={y + h + 33} textAnchor="middle" className="svg-muted">{sub}</text>}
    </g>
  )
}

function Arrow({ x1, x2, y }) {
  return <path d={`M${x1},${y} L${x2 - 6},${y} M${x2 - 11},${y - 5} L${x2 - 5},${y} L${x2 - 11},${y + 5}`} className="arrow" />
}

export default function LineDiagram({ config, state, selected, onSelect }) {
  const stations = config.stations
  const byStation = {}
  state.machines.forEach((m) => { (byStation[m.station] ||= []).push(m) })
  const buffers = Object.fromEntries(state.buffers.map((b) => [b.id, b]))
  const maxM = Math.max(...stations.map((s) => (byStation[s.id] || []).length), 1)
  const colH = maxM * MH + (maxM - 1) * MGAP
  const H = TOP + colH + 50
  const midY = TOP + colH / 2
  const W = END_W + GAP + stations.length * (MW + GAP) + (stations.length - 1) * (BW + GAP) + END_W
  const bn = state.bottleneck

  const items = []
  let x = 0
  const backlog = buffers.backlog
  items.push(
    <g key="in">
      <rect x={x} y={midY - 34} width={END_W} height={68} rx={10} className="endcap" />
      <text x={x + END_W / 2} y={midY - 10} textAnchor="middle" className="svg-muted">Orders waiting</text>
      <text x={x + END_W / 2} y={midY + 16} textAnchor="middle" className="svg-big">{backlog?.len ?? 0}</text>
    </g>,
  )
  x += END_W
  stations.forEach((st, i) => {
    items.push(<Arrow key={`a${i}`} x1={x + 2} x2={x + GAP} y={midY} />)
    x += GAP
    const ms = byStation[st.id] || []
    const isBn = bn?.station === st.id
    const share = bn?.shares?.[st.id]
    const colX = x
    items.push(
      <g key={st.id}>
        <text x={colX} y={14} className="svg-strong">{st.name}</text>
        {isBn && (
          <g>
            <rect x={colX} y={22} width={112} height={18} rx={9} className="bn-badge" />
            <text x={colX + 56} y={35} textAnchor="middle" className="bn-text">BOTTLENECK · {pct(share)}</text>
          </g>
        )}
        {ms.map((m, k) => {
          const y = TOP + (colH - (ms.length * MH + (ms.length - 1) * MGAP)) / 2 + k * (MH + MGAP)
          const s = STATE[m.state]
          const health = Math.max(m.health?.proc_time?.score || 0, m.health?.power?.score || 0)
          return (
            <g key={m.id} className={`machine ${selected === m.id ? 'sel' : ''} ${isBn ? 'bn' : ''}`} onClick={() => onSelect(m.id)}
              role="button" tabIndex={0} aria-label={`${m.name}: ${s.label}`}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onSelect(m.id)}>
              <rect x={colX} y={y} width={MW} height={MH} rx={10} className="machine-box" />
              <rect x={colX} y={y} width={MW} height={26} rx={10} style={{ fill: s.color }} className="state-bar" />
              <rect x={colX} y={y + 16} width={MW} height={10} style={{ fill: s.color }} className="state-bar" />
              <text x={colX + 10} y={y + 18} className="state-text">{s.icon} {s.label.toUpperCase()}</text>
              <text x={colX + 10} y={y + 45} className="svg-strong">{ms.length > 1 ? `#${k + 1} ` : ''}{m.id}</text>
              <text x={colX + 10} y={y + 63} className="svg-muted">Speed {pct(m.speed)} · {m.jobs} parts</text>
              <text x={colX + 10} y={y + 80} className="svg-muted">Avail. {pct(m.availability, 1)} · {m.power_kw} kW</text>
              {health >= 0.5 && (
                <text x={colX + 10} y={y + 96} className={health >= 1 ? 'svg-alert' : 'svg-warn'}>
                  ⚠ {health >= 1 ? 'Anomaly detected' : 'Health drifting'}
                </text>
              )}
              {(m.stop_requested || m.pm_requested) && m.state !== 'stopped' && m.state !== 'maintenance' && (
                <text x={colX + MW - 10} y={y + 45} textAnchor="end" className="svg-warn">
                  {m.stop_requested ? 'stop pending' : 'PM pending'}
                </text>
              )}
            </g>
          )
        })}
      </g>,
    )
    x += MW
    const buf = buffers[`after_${st.id}`]
    if (buf) {
      items.push(<Arrow key={`b${i}`} x1={x + 2} x2={x + GAP} y={midY} />)
      x += GAP
      items.push(<Tank key={`t${i}`} x={x} y={midY - 45} h={90} label="Buffer" len={buf.len} capacity={buf.capacity} />)
      x += BW
    }
  })
  items.push(<Arrow key="aout" x1={x + 2} x2={x + GAP} y={midY} />)
  x += GAP
  items.push(
    <g key="out">
      <rect x={x} y={midY - 34} width={END_W} height={68} rx={10} className="endcap" />
      <text x={x + END_W / 2} y={midY - 10} textAnchor="middle" className="svg-muted">Shipped</text>
      <text x={x + END_W / 2} y={midY + 16} textAnchor="middle" className="svg-big">{state.completed_total}</text>
    </g>,
  )

  return (
    <div>
      <div className="diagram-scroll">
        <svg viewBox={`-4 0 ${W + 8} ${H}`} style={{ minWidth: Math.min(W, 980) }} className="diagram" role="img"
          aria-label="Production line diagram">
          {items}
        </svg>
      </div>
      <Legend items={STATE_ORDER.map((k) => ({ label: STATE[k].label, color: STATE[k].color }))} />
    </div>
  )
}
