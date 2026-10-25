export function StatTile({ label, value, unit, sub, tone }) {
  return (
    <div className={`stat ${tone || ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}{unit && <span className="unit"> {unit}</span>}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  )
}

export function Legend({ items }) {
  return (
    <div className="legend">
      {items.map((it) => (
        <span key={it.label} className="legend-item">
          <span className="swatch" style={{ background: it.color }} />{it.label}
        </span>
      ))}
    </div>
  )
}

export function ChartTooltip({ active, payload, label, labelFormatter, valueFormatter }) {
  if (!active || !payload?.length) return null
  return (
    <div className="chart-tip">
      <div className="chart-tip-head">{labelFormatter ? labelFormatter(label) : label}</div>
      {payload.map((p) => (
        <div key={p.dataKey} className="chart-tip-row">
          <span className="swatch" style={{ background: p.color || p.stroke || p.fill }} />
          <span className="grow">{p.name}</span>
          <b>{valueFormatter ? valueFormatter(p.value, p) : p.value}</b>
        </div>
      ))}
    </div>
  )
}

export function Progress({ value }) {
  return (
    <div className="progress" role="progressbar" aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100}>
      <div style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  )
}

export function Delta({ d, unit, higherIsBetter, digits = 2 }) {
  if (!d) return null
  const tone = d.better ? 'good' : d.worse ? 'bad' : 'neutral'
  const sign = d.diff > 0 ? '+' : ''
  return (
    <span className={`delta ${tone}`} title={d.significant ? 'Statistically significant (95%)' : 'Not significant: within run-to-run noise'}>
      {d.better ? '▲ ' : d.worse ? '▼ ' : ''}{sign}{d.diff.toFixed(digits)} {unit}
      <span className="muted"> ±{d.ci95.toFixed(digits)}</span>
      {!d.significant && <span className="muted"> (n.s.)</span>}
    </span>
  )
}
