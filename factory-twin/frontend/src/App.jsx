import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { useLive } from './useLive.js'
import LiveView from './components/LiveView.jsx'
import ScenariosView from './components/ScenariosView.jsx'
import CompareView from './components/CompareView.jsx'
import OptimizerView from './components/OptimizerView.jsx'
import AnomalyLab from './components/AnomalyLab.jsx'

const TABS = [
  ['live', 'Live twin'],
  ['scenarios', 'Scenarios'],
  ['compare', 'Compare scenarios'],
  ['optimize', 'Bottleneck optimizer'],
  ['anomaly', 'Anomaly lab'],
]

export default function App() {
  const [tab, setTab] = useState(() => {
    try { return localStorage.getItem('twin.tab') || 'live' } catch { return 'live' }
  })
  const [layout, setLayout] = useState(null)       // static description of the live line
  const [state, setState] = useState(null)         // live tick
  const [events, setEvents] = useState([])
  const [scenarios, setScenarios] = useState([])
  const [toast, setToast] = useState(null)
  const expListeners = useRef(new Set())

  const loadScenarios = useCallback(() => api.scenarios().then(setScenarios), [])
  useEffect(() => { loadScenarios() }, [loadScenarios])
  useEffect(() => { try { localStorage.setItem('twin.tab', tab) } catch { /* ignore */ } }, [tab])

  const loadEvents = useCallback(() => api.liveEvents().then(setEvents).catch(() => {}), [])

  const connected = useLive(({ kind, data }) => {
    if (kind === 'tick') setState(data)
    else if (kind === 'reset') { setLayout(data); setEvents([]); loadEvents() }
    else if (kind === 'event') setEvents((ev) => [data, ...ev].slice(0, 300))
    else if (kind === 'experiment') expListeners.current.forEach((fn) => fn(data))
  })

  const onExperiment = useCallback((fn) => {
    expListeners.current.add(fn)
    return () => expListeners.current.delete(fn)
  }, [])

  const notify = useCallback((text, error = false) => {
    setToast({ text, error })
    setTimeout(() => setToast(null), 4000)
  }, [])

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden>⬢</span>
          <div>
            <h1>Smart Factory Digital Twin</h1>
            <p>SimPy · FastAPI · PostgreSQL · React</p>
          </div>
          <span className="sim-badge" title="All machines, parts and data in this app are simulated">SIMULATED FACTORY</span>
        </div>
        <span className={`pill ${connected ? 'ok' : 'bad'}`}>{connected ? 'Live' : 'Reconnecting…'}</span>
      </header>

      <nav className="tabs" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{label}</button>
        ))}
      </nav>

      {tab === 'live' && <LiveView layout={layout} state={state} events={events} scenarios={scenarios} notify={notify} />}
      {tab === 'scenarios' && <ScenariosView scenarios={scenarios} reload={loadScenarios} notify={notify}
        onRunLive={async (id) => { await api.liveStart(id, 1); setTab('live') }} />}
      {tab === 'compare' && <CompareView scenarios={scenarios} onExperiment={onExperiment} notify={notify} />}
      {tab === 'optimize' && <OptimizerView scenarios={scenarios} onExperiment={onExperiment} notify={notify} reloadScenarios={loadScenarios} />}
      {tab === 'anomaly' && <AnomalyLab scenarios={scenarios} onExperiment={onExperiment} notify={notify} />}

      <footer className="disclaimer">
        Simulated factory for demonstration. This is a virtual model, not a validated digital twin of a real plant.
      </footer>
      {toast && <div className={`toast ${toast.error ? 'error' : ''}`} role="status">{toast.text}</div>}
    </div>
  )
}
