export function formatRelativeTime(ts: number | null | undefined): string {
  if (!ts) return 'Never'
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts))
  if (diff < 5) return 'Just now'
  if (diff < 60) return `${diff}s ago`
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return `${Math.floor(diff / 86400)}d ago`
}

export function formatClock(ts: number | null | undefined): string {
  if (!ts) return '--:--:--'
  return new Date(ts * 1000).toLocaleTimeString([], {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export function formatShortTime(ts: number, rangeKey: string): string {
  const d = new Date(ts * 1000)
  if (rangeKey === '7d') {
    return d.toLocaleDateString([], { month: 'short', day: 'numeric' })
  }
  return d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit' })
}

export function formatMs(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—'
  if (val < 1) return `${val.toFixed(2)} ms`
  if (val < 100) return `${val.toFixed(1)} ms`
  return `${Math.round(val)} ms`
}

export function formatMb(val: number | null | undefined): string {
  if (!val || val <= 0) return '0 MB'
  if (val >= 1024) return `${(val / 1024).toFixed(2)} GB`
  return `${Math.round(val)} MB`
}

export function deviceDisplayName(d: { custom_name?: string; hostname?: string; vendor?: string; ip: string }): string {
  if (d.custom_name?.trim()) return d.custom_name.trim()
  if (d.hostname?.trim()) return d.hostname.trim()
  if (d.vendor?.trim() && d.vendor !== 'Randomized MAC') return `${d.vendor} (${d.ip.split('.').pop()})`
  return d.ip
}

/** Format bytes per second into human-readable Mbps / Kbps. */
export function formatSpeed(bytesPerSec: number | null | undefined): string {
  const bps = Math.max(0, Number(bytesPerSec || 0)) * 8
  if (bps === 0) return '0 Kbps'
  if (bps < 1000) return `${Math.round(bps)} bps`
  if (bps < 1_000_000) return `${(bps / 1000).toFixed(bps < 10_000 ? 1 : 0)} Kbps`
  const mbps = bps / 1_000_000
  if (mbps < 100) return `${mbps.toFixed(1)} Mbps`
  return `${Math.round(mbps)} Mbps`
}

/** Format bytes into B, KB, MB, GB, or TB. */
export function formatBytes(bytes: number | null | undefined): string {
  const b = Math.max(0, Number(bytes || 0))
  if (b < 1024) return `${Math.round(b)} B`
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MB`
  if (b < 1024 ** 4) return `${(b / 1024 ** 3).toFixed(2)} GB`
  return `${(b / 1024 ** 4).toFixed(2)} TB`
}

/** Format duration in seconds into compact human text (e.g. 9h 59m 12s, 3d 4h 15m). */
export function formatDuration(seconds: number | null | undefined): string {
  const total = Math.max(0, Math.floor(Number(seconds || 0)))
  if (total === 0) return '—'
  const d = Math.floor(total / 86400)
  const h = Math.floor((total % 86400) / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (d > 0) return `${d}d ${h}h ${m}m`
  if (h > 0) return `${h}h ${m}m ${s}s`
  if (m > 0) return `${m}m ${s}s`
  return `${s}s`
}

export function formatDateTime(ts: number | null | undefined): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
  })
}
