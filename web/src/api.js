const BASE = import.meta.env.VITE_API_BASE || ''

export async function fetchLatest() {
  const r = await fetch(`${BASE}/api/latest`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export async function fetchSeries({ target, from, to, bucket = 60 }) {
  const params = new URLSearchParams()
  if (target) params.set('target', target)
  if (from) params.set('from', from)
  if (to) params.set('to', to)
  params.set('bucket', bucket)
  const r = await fetch(`${BASE}/api/history/pings/series?${params}`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export async function fetchPings({ target, from, to, failuresOnly = false, limit = 500 }) {
  const params = new URLSearchParams()
  if (target) params.set('target', target)
  if (from) params.set('from', from)
  if (to) params.set('to', to)
  if (failuresOnly) params.set('failures_only', 'true')
  params.set('limit', limit)
  const r = await fetch(`${BASE}/api/history/pings?${params}`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export async function fetchAlerts({ target, from, to, limit = 200 }) {
  const params = new URLSearchParams()
  if (target) params.set('target', target)
  if (from) params.set('from', from)
  if (to) params.set('to', to)
  params.set('limit', limit)
  const r = await fetch(`${BASE}/api/history/alerts?${params}`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export async function fetchConfig() {
  const r = await fetch(`${BASE}/api/config`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return r.json()
}

export function tsToLocal(epoch) {
  return new Date(epoch * 1000).toLocaleString()
}
