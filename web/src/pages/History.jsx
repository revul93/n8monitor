import { useState, useEffect, useCallback } from 'react'
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend
} from 'recharts'
import { fetchSeries, fetchPings, fetchAlerts, fetchConfig, tsToLocal } from '../api.js'

const COLORS = ['#3b82f6','#22c55e','#a855f7','#eab308','#f97316','#06b6d4']

function toEpoch(dtLocalStr) {
  if (!dtLocalStr) return undefined
  return Math.floor(new Date(dtLocalStr).getTime() / 1000)
}

function nowMinus(hours) {
  const d = new Date()
  d.setHours(d.getHours() - hours)
  return d.toISOString().slice(0, 16)
}

function nowStr() {
  return new Date().toISOString().slice(0, 16)
}

export default function History() {
  const [targets, setTargets] = useState([])
  const [selectedTarget, setSelectedTarget] = useState('')
  const [fromDt, setFromDt] = useState(nowMinus(6))
  const [toDt, setToDt] = useState(nowStr())
  const [failuresOnly, setFailuresOnly] = useState(false)
  const [bucket, setBucket] = useState(60)

  const [series, setSeries] = useState([])
  const [pings, setPings] = useState([])
  const [alertEvents, setAlertEvents] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    fetchConfig()
      .then(cfg => {
        const tgts = (cfg.targets || []).map(t => t.name)
        setTargets(tgts)
      })
      .catch(() => {})
  }, [])

  const search = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const from = toEpoch(fromDt)
      const to = toEpoch(toDt)
      const target = selectedTarget || undefined
      const [ser, pgs, alts] = await Promise.all([
        fetchSeries({ target, from, to, bucket }),
        fetchPings({ target, from, to, failuresOnly }),
        fetchAlerts({ target, from, to }),
      ])
      setSeries(ser)
      setPings(pgs)
      setAlertEvents(alts)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [selectedTarget, fromDt, toDt, failuresOnly, bucket])

  useEffect(() => { search() }, [])

  // Build chart data grouped by bucket_ts
  const chartTargets = selectedTarget
    ? [selectedTarget]
    : [...new Set(series.map(s => s.target_name))]

  const rttGrouped = {}
  const lossGrouped = {}
  for (const pt of series) {
    if (!rttGrouped[pt.bucket_ts]) rttGrouped[pt.bucket_ts] = { ts: pt.bucket_ts, label: new Date(pt.bucket_ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
    if (!lossGrouped[pt.bucket_ts]) lossGrouped[pt.bucket_ts] = { ts: pt.bucket_ts, label: new Date(pt.bucket_ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
    rttGrouped[pt.bucket_ts][pt.target_name] = pt.avg_rtt_ms != null ? +pt.avg_rtt_ms.toFixed(2) : null
    lossGrouped[pt.bucket_ts][pt.target_name] = pt.avg_loss_pct != null ? +pt.avg_loss_pct.toFixed(1) : null
  }
  const rttData = Object.values(rttGrouped).sort((a, b) => a.ts - b.ts)
  const lossData = Object.values(lossGrouped).sort((a, b) => a.ts - b.ts)

  return (
    <div className="page">
      <div className="page-title">History</div>

      {/* Filters */}
      <div className="filters">
        <div className="filter-group">
          <label>Target</label>
          <select value={selectedTarget} onChange={e => setSelectedTarget(e.target.value)}>
            <option value="">All targets</option>
            {targets.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </div>
        <div className="filter-group">
          <label>From</label>
          <input type="datetime-local" value={fromDt} onChange={e => setFromDt(e.target.value)} />
        </div>
        <div className="filter-group">
          <label>To</label>
          <input type="datetime-local" value={toDt} onChange={e => setToDt(e.target.value)} />
        </div>
        <div className="filter-group">
          <label>Bucket (s)</label>
          <select value={bucket} onChange={e => setBucket(Number(e.target.value))}>
            <option value={30}>30s</option>
            <option value={60}>1 min</option>
            <option value={300}>5 min</option>
            <option value={900}>15 min</option>
            <option value={3600}>1 hour</option>
          </select>
        </div>
        <label className="checkbox-group">
          <input type="checkbox" checked={failuresOnly} onChange={e => setFailuresOnly(e.target.checked)} />
          Failures only
        </label>
        <button onClick={search} disabled={loading}>
          {loading ? 'Loading…' : 'Apply'}
        </button>
      </div>

      {error && <div className="error">Error: {error}</div>}

      {/* Charts */}
      {rttData.length > 0 && (
        <div className="charts-grid">
          <div className="card">
            <div className="chart-title">RTT avg (ms)</div>
            <ResponsiveContainer width="100%" height={200}>
              <LineChart data={rttData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" />
                <XAxis dataKey="label" tick={{ fill: '#8892a4', fontSize: 11 }} />
                <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} unit=" ms" />
                <Tooltip contentStyle={{ background: '#1a1d27', border: '1px solid #2a2d3a', color: '#e2e8f0' }} />
                <Legend wrapperStyle={{ color: '#8892a4', fontSize: 12 }} />
                {chartTargets.map((t, i) => (
                  <Line key={t} type="monotone" dataKey={t} stroke={COLORS[i % COLORS.length]}
                    dot={false} strokeWidth={2} connectNulls />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="card">
            <div className="chart-title">Packet Loss (%)</div>
            <ResponsiveContainer width="100%" height={200}>
              <LineChart data={lossData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" />
                <XAxis dataKey="label" tick={{ fill: '#8892a4', fontSize: 11 }} />
                <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} unit="%" domain={[0,100]} />
                <Tooltip contentStyle={{ background: '#1a1d27', border: '1px solid #2a2d3a', color: '#e2e8f0' }} />
                <Legend wrapperStyle={{ color: '#8892a4', fontSize: 12 }} />
                {chartTargets.map((t, i) => (
                  <Line key={t} type="monotone" dataKey={t} stroke={COLORS[i % COLORS.length]}
                    dot={false} strokeWidth={2} connectNulls />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Alert Events Table */}
      <div className="section-title">Alert Events ({alertEvents.length})</div>
      <div className="card" style={{ marginBottom: 24, overflowX: 'auto' }}>
        {alertEvents.length === 0
          ? <div className="empty">No alert events in range</div>
          : (
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Target</th>
                  <th>Rule</th>
                  <th>Event</th>
                </tr>
              </thead>
              <tbody>
                {alertEvents.map(ev => (
                  <tr key={ev.id}>
                    <td>{tsToLocal(ev.ts)}</td>
                    <td>{ev.target_name}</td>
                    <td>{ev.rule_name}</td>
                    <td>
                      <span className={ev.event_type === 'ALERT' ? 'tag-alert' : 'tag-recovered'}>
                        {ev.event_type}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>

      {/* Pings Table */}
      <div className="section-title">Ping Samples ({pings.length})</div>
      <div className="card" style={{ overflowX: 'auto' }}>
        {pings.length === 0
          ? <div className="empty">No ping samples in range</div>
          : (
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Target</th>
                  <th>Host</th>
                  <th>Status</th>
                  <th>Loss %</th>
                  <th>RTT avg</th>
                  <th>Sent/Recv</th>
                </tr>
              </thead>
              <tbody>
                {pings.map(p => (
                  <tr key={p.id}>
                    <td>{tsToLocal(p.ts)}</td>
                    <td>{p.target_name}</td>
                    <td>{p.target_host}</td>
                    <td>
                      <span className={p.success ? 'tag-up' : 'tag-down'}>
                        {p.success ? 'UP' : 'DOWN'}
                      </span>
                    </td>
                    <td>{p.loss_pct != null ? p.loss_pct.toFixed(0) + '%' : '–'}</td>
                    <td>{p.rtt_avg_ms != null ? p.rtt_avg_ms.toFixed(1) + ' ms' : '–'}</td>
                    <td>{p.sent}/{p.received}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>
    </div>
  )
}
