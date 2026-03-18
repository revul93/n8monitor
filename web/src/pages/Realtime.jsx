import { useState, useEffect, useCallback } from 'react'
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend
} from 'recharts'
import { fetchLatest, fetchSeries, tsToLocal } from '../api.js'

const REFRESH_MS = 5000
const CHART_WINDOW_S = 15 * 60  // 15 minutes
const CHART_BUCKET = 30          // 30-second buckets

const COLORS = ['#3b82f6','#22c55e','#a855f7','#eab308','#f97316','#06b6d4']

function StatusTile({ item }) {
  const status = item.success === 1 ? 'up' : item.success === 0 ? 'down' : 'unknown'
  const label = status === 'up' ? 'UP' : status === 'down' ? 'DOWN' : '–'
  return (
    <div className={`tile ${status}`}>
      <div className="tile-name">{item.target_name}</div>
      <div className="tile-host">{item.target_host}</div>
      <div className="tile-status">
        <span className={`dot ${status}`} />
        <span className={`tag-${status === 'up' ? 'up' : 'down'}`}>{label}</span>
      </div>
      <div className="tile-metrics">
        <span>RTT {item.rtt_avg_ms != null ? item.rtt_avg_ms.toFixed(1) + ' ms' : '–'}</span>
        <span>Loss {item.loss_pct != null ? item.loss_pct.toFixed(0) + '%' : '–'}</span>
      </div>
      {item.active_alert_rules && item.active_alert_rules.length > 0 && (
        <div className="tile-alerts">
          {item.active_alert_rules.map(r => (
            <span key={r} className="alert-badge">⚠ {r}</span>
          ))}
        </div>
      )}
    </div>
  )
}

function RttChart({ seriesData, targets }) {
  const grouped = {}
  for (const pt of seriesData) {
    if (!grouped[pt.bucket_ts]) grouped[pt.bucket_ts] = { ts: pt.bucket_ts }
    grouped[pt.bucket_ts][pt.target_name] = pt.avg_rtt_ms != null ? +pt.avg_rtt_ms.toFixed(2) : null
  }
  const data = Object.values(grouped).sort((a, b) => a.ts - b.ts).map(d => ({
    ...d,
    label: new Date(d.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }))
  return (
    <div className="card">
      <div className="chart-title">RTT avg (ms) – last 15 min</div>
      <ResponsiveContainer width="100%" height={200}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" />
          <XAxis dataKey="label" tick={{ fill: '#8892a4', fontSize: 11 }} />
          <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} unit=" ms" />
          <Tooltip contentStyle={{ background: '#1a1d27', border: '1px solid #2a2d3a', color: '#e2e8f0' }} />
          <Legend wrapperStyle={{ color: '#8892a4', fontSize: 12 }} />
          {targets.map((t, i) => (
            <Line key={t} type="monotone" dataKey={t} stroke={COLORS[i % COLORS.length]}
              dot={false} strokeWidth={2} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

function LossChart({ seriesData, targets }) {
  const grouped = {}
  for (const pt of seriesData) {
    if (!grouped[pt.bucket_ts]) grouped[pt.bucket_ts] = { ts: pt.bucket_ts }
    grouped[pt.bucket_ts][pt.target_name] = pt.avg_loss_pct != null ? +pt.avg_loss_pct.toFixed(1) : null
  }
  const data = Object.values(grouped).sort((a, b) => a.ts - b.ts).map(d => ({
    ...d,
    label: new Date(d.ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }))
  return (
    <div className="card">
      <div className="chart-title">Packet Loss (%) – last 15 min</div>
      <ResponsiveContainer width="100%" height={200}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" />
          <XAxis dataKey="label" tick={{ fill: '#8892a4', fontSize: 11 }} />
          <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} unit="%" domain={[0, 100]} />
          <Tooltip contentStyle={{ background: '#1a1d27', border: '1px solid #2a2d3a', color: '#e2e8f0' }} />
          <Legend wrapperStyle={{ color: '#8892a4', fontSize: 12 }} />
          {targets.map((t, i) => (
            <Line key={t} type="monotone" dataKey={t} stroke={COLORS[i % COLORS.length]}
              dot={false} strokeWidth={2} connectNulls />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}

export default function Realtime() {
  const [latest, setLatest] = useState([])
  const [series, setSeries] = useState([])
  const [error, setError] = useState(null)
  const [lastRefresh, setLastRefresh] = useState(null)

  const refresh = useCallback(async () => {
    try {
      const now = Math.floor(Date.now() / 1000)
      const fromTs = now - CHART_WINDOW_S
      const [lat, ser] = await Promise.all([
        fetchLatest(),
        fetchSeries({ from: fromTs, to: now, bucket: CHART_BUCKET }),
      ])
      setLatest(lat)
      setSeries(ser)
      setLastRefresh(new Date())
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [])

  useEffect(() => {
    refresh()
    const id = setInterval(refresh, REFRESH_MS)
    return () => clearInterval(id)
  }, [refresh])

  const targets = [...new Set(series.map(s => s.target_name))]

  return (
    <div className="page">
      <div className="page-title">Realtime Monitor</div>
      {lastRefresh && (
        <div className="refresh-hint">Auto-refreshes every 5s · Last: {lastRefresh.toLocaleTimeString()}</div>
      )}
      {error && <div className="error">Error: {error}</div>}
      <div className="tiles">
        {latest.length === 0 && !error && <div className="loading">Loading…</div>}
        {latest.map(item => <StatusTile key={item.target_name} item={item} />)}
      </div>
      {(series.length > 0 || latest.length > 0) && (
        <div className="charts-grid">
          <RttChart seriesData={series} targets={targets.length ? targets : latest.map(l => l.target_name)} />
          <LossChart seriesData={series} targets={targets.length ? targets : latest.map(l => l.target_name)} />
        </div>
      )}
    </div>
  )
}
