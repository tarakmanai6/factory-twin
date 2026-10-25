import { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'
import { Progress } from './ui.jsx'

/** List + selection of experiments of one kind, kept fresh by WebSocket notifications. */
export function useExperiments(kind, onExperiment) {
  const [list, setList] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)

  const load = useCallback(() => api.experiments(kind).then((l) => {
    setList(l)
    setSelectedId((cur) => cur ?? l.find((e) => e.status === 'done')?.id ?? l[0]?.id ?? null)
  }), [kind])

  useEffect(() => { load() }, [load])

  useEffect(() => onExperiment((msg) => {
    setList((l) => l.some((e) => e.id === msg.id) ? l.map((e) => (e.id === msg.id ? { ...e, ...msg } : e)) : l)
    if (msg.status === 'done' || msg.status === 'failed' || !msg.status || msg.status === 'queued') load()
    if (msg.id === selectedId && (msg.status === 'done' || msg.status === 'failed')) api.experiment(msg.id).then(setDetail)
  }), [onExperiment, load, selectedId])

  useEffect(() => {
    if (!selectedId) { setDetail(null); return }
    api.experiment(selectedId).then(setDetail).catch(() => setDetail(null))
  }, [selectedId])

  const submitted = (row) => { setSelectedId(row.id); load() }
  return { list, selectedId, setSelectedId, detail, submitted, reload: load }
}

export function ExperimentHistory({ list, selectedId, onSelect, onDelete }) {
  return (
    <div className="exp-list">
      <h3>Previous runs</h3>
      <ul>
        {list.map((e) => (
          <li key={e.id} className={e.id === selectedId ? 'active' : ''} onClick={() => onSelect(e.id)}>
            <div className="exp-title">#{e.id} {e.title}</div>
            <div className="exp-meta">
              <span className={`badge ${e.status === 'done' ? 'good' : e.status === 'failed' ? 'critical' : 'warning'}`}>{e.status}</span>
              {e.status === 'running' && <Progress value={e.progress || 0} />}
              {(e.status === 'done' || e.status === 'failed') && onDelete && (
                <button className="link" onClick={(ev) => { ev.stopPropagation(); onDelete(e.id) }}>remove</button>
              )}
            </div>
          </li>
        ))}
        {!list.length && <li className="muted small">Nothing yet. Run one with the form.</li>}
      </ul>
    </div>
  )
}

export function ExperimentStatus({ detail }) {
  if (!detail) return <div className="empty">Select or start an experiment.</div>
  if (detail.status === 'failed') return <div className="error-box">This experiment failed: {detail.error?.split('\n')[0]}</div>
  if (detail.status !== 'done') {
    return (
      <div className="empty">
        <p>Running simulations… {Math.round((detail.progress || 0) * 100)}%</p>
        <Progress value={detail.progress || 0} />
      </div>
    )
  }
  return null
}
