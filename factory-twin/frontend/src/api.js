async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  })
  if (res.status === 204) return null
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const d = data?.detail
    const msg = Array.isArray(d) ? d.map((e) => `${(e.loc || []).slice(1).join('.')}: ${e.msg}`).join('; ') : d
    throw new Error(msg || res.statusText)
  }
  return data
}

export const api = {
  scenarios: () => request('/scenarios'),
  createScenario: (cfg) => request('/scenarios', { method: 'POST', body: cfg }),
  updateScenario: (id, cfg) => request(`/scenarios/${id}`, { method: 'PUT', body: cfg }),
  deleteScenario: (id) => request(`/scenarios/${id}`, { method: 'DELETE' }),

  live: () => request('/live'),
  liveState: () => request('/live/state'),
  liveStart: (scenario_id, seed) => request('/live/start', { method: 'POST', body: { scenario_id, seed } }),
  liveControl: (action, value) => request('/live/control', { method: 'POST', body: { action, value } }),
  machineAction: (id, body) => request(`/live/machines/${id}`, { method: 'POST', body }),
  liveHistory: () => request('/live/history?limit=1500'),
  liveEvents: () => request('/live/events?limit=150'),

  experiments: (kind) => request(`/experiments${kind ? `?kind=${kind}` : ''}`),
  experiment: (id) => request(`/experiments/${id}`),
  deleteExperiment: (id) => request(`/experiments/${id}`, { method: 'DELETE' }),
  runCompare: (body) => request('/experiments/compare', { method: 'POST', body }),
  runOptimize: (body) => request('/experiments/optimize', { method: 'POST', body }),
  runAnomalyEval: (body) => request('/experiments/anomaly-eval', { method: 'POST', body }),
}

/** simulated minutes -> "Day 2 · 14:05" */
export function simClock(t) {
  const day = Math.floor(t / 1440) + 1
  const m = Math.floor(t % 1440)
  return `Day ${day} · ${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}

export function simHours(t) {
  return `${(t / 60).toFixed(t < 600 ? 1 : 0)} h`
}

export const fmt = (v, d = 1) => (v == null || Number.isNaN(v) ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d }))
export const pct = (v, d = 0) => (v == null ? '—' : `${(v * 100).toFixed(d)}%`)

// Machine states use the reserved status colours, always shown with a text label.
export const STATE = {
  running: { label: 'Running', color: 'var(--st-good)', icon: '▶' },
  idle: { label: 'Idle (starved)', color: 'var(--st-idle)', icon: '◌' },
  blocked: { label: 'Blocked', color: 'var(--st-warning)', icon: '⏸' },
  failed: { label: 'Failed', color: 'var(--st-critical)', icon: '✕' },
  maintenance: { label: 'Maintenance', color: 'var(--st-maint)', icon: '⚙' },
  stopped: { label: 'Stopped', color: 'var(--st-stopped)', icon: '■' },
}
export const STATE_ORDER = ['running', 'idle', 'blocked', 'failed', 'maintenance', 'stopped']

// categorical series (fixed order, validated reference palette)
export const SERIES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)',
  'var(--series-5)', 'var(--series-6)', 'var(--series-7)']
