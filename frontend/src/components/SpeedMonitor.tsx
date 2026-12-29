import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowRight, ArrowUp, MagnifyingGlass, WarningCircle } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type { BandwidthResponse, BandwidthUsageResponse, TabId, UsageSlab } from '../types'
import { formatBytes, formatShortTime, formatSpeed } from '../lib/format'

const RANGES = ['2m', '15m', '1h', '6h', '24h', '7d'] as const
const USAGE_SLABS: Array<{ id: UsageSlab; label: string }> = [
  { id: 'session', label: 'Session' },
  { id: '1h', label: '1h' },
  { id: '3h', label: '3h' },
  { id: '6h', label: '6h' },
  { id: '12h', label: '12h' },
  { id: '1d', label: '1d' },
  { id: '1w', label: '1w' },
  { id: '1m', label: '1m' },
  { id: 'custom', label: 'Custom' },
]
type SortKey = 'speed' | 'total' | 'down' | 'up'

function toLocalDatetimeInput(ts: number): string {
  const d = new Date(ts * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

interface SpeedMonitorProps {
  data: BandwidthResponse | null
  range: string
  onRangeChange: (r: string) => void
  loading: boolean
  onNavigate: (tab: TabId) => void
}

export function SpeedMonitor({ data, range, onRangeChange, loading, onNavigate }: SpeedMonitorProps) {
  const [usageSlab, setUsageSlab] = useState<UsageSlab>('session')
  const [usageData, setUsageData] = useState<BandwidthUsageResponse | null>(null)
  const [fromInput, setFromInput] = useState(() => toLocalDatetimeInput(Math.floor(Date.now() / 1000) - 86400))
  const [toInput, setToInput] = useState(() => toLocalDatetimeInput(Math.floor(Date.now() / 1000)))
  const [appliedCustom, setAppliedCustom] = useState<{ start: number; end: number } | null>(null)

  const [sortKey, setSortKey] = useState<SortKey>('speed')
  const [search, setSearch] = useState('')
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const fetchUsageSlab = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ slab: usageSlab })
      if (usageSlab === 'custom') {
        if (!appliedCustom) return
        qs.set('start', String(appliedCustom.start))
        qs.set('end', String(appliedCustom.end))
      }
      const res = await apiFetch<BandwidthUsageResponse>(`/api/bandwidth/usage?${qs.toString()}`)
      setUsageData(res)
    } catch {
      // keep previous data
    }
  }, [usageSlab, appliedCustom])

  useEffect(() => {
    fetchUsageSlab()
    if (usageSlab === 'custom') return
    const id = setInterval(fetchUsageSlab, 15000)
    return () => clearInterval(id)
  }, [fetchUsageSlab, usageSlab])

  const net = data?.network
  const series = data?.series || []
  const isRouter = Boolean(data?.source && data.source !== 'host_interface')
  const providerName = data?.router_status?.provider_name || 'router'

  const capacityBps = Math.max(1, ((net?.capacity_mbps || 200) * 1_000_000) / 8)
  const combinedBps = (net?.down_bps || 0) + (net?.up_bps || 0)
  const utilPct = Math.min(100, ((net?.down_bps || 0) / capacityBps) * 100)

  const totalDown =
    usageSlab === 'session'
      ? net?.router_down_bytes || usageData?.network.down_bytes || 0
      : usageData?.network.down_bytes ?? net?.today_down_bytes ?? 0
  const totalUp =
    usageSlab === 'session'
      ? net?.router_up_bytes || usageData?.network.up_bytes || 0
      : usageData?.network.up_bytes ?? net?.today_up_bytes ?? 0
  const totalAll = totalDown + totalUp

  const W = 960
  const H = 240
  const PAD_L = 56
  const PAD_R = 14
  const PAD_T = 16
  const PAD_B = 28
  const innerW = W - PAD_L - PAD_R
  const innerH = H - PAD_T - PAD_B

  const yMaxMbps = useMemo(() => {
    let maxBytes = 125_000
    for (const p of series) {
      if (p.down_bps > maxBytes) maxBytes = p.down_bps
      if (p.up_bps > maxBytes) maxBytes = p.up_bps
    }
    const mbps = (maxBytes * 8) / 1_000_000
    if (mbps <= 2) return 2
    if (mbps <= 5) return 5
    if (mbps <= 10) return 10
    return Math.ceil((mbps * 1.2) / 5) * 5
  }, [series])

  const xFor = (idx: number) =>
    series.length <= 1 ? PAD_L + innerW / 2 : PAD_L + (idx / (series.length - 1)) * innerW
  const yFor = (bytesPerSec: number) => {
    const mbps = (Math.max(0, bytesPerSec) * 8) / 1_000_000
    return PAD_T + innerH - (Math.min(yMaxMbps, mbps) / yMaxMbps) * innerH
  }

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => yMaxMbps * f)
  const xTickIndices = useMemo(() => {
    if (series.length <= 1) return series.length ? [0] : []
    const steps = Math.min(6, series.length - 1)
    const out: number[] = []
    for (let i = 0; i <= steps; i++) {
      out.push(Math.round((i / steps) * (series.length - 1)))
    }
    return Array.from(new Set(out))
  }, [series])

  const { downPath, downArea, upPath } = useMemo(() => {
    if (series.length === 0) return { downPath: '', downArea: '', upPath: '' }
    let dP = ''
    let dA = ''
    let uP = ''
    series.forEach((p, idx) => {
      const x = xFor(idx)
      const yd = yFor(p.down_bps)
      const yu = yFor(p.up_bps)
      if (idx === 0) {
        dP = `M ${x.toFixed(1)} ${yd.toFixed(1)}`
        dA = `M ${x.toFixed(1)} ${(PAD_T + innerH).toFixed(1)} L ${x.toFixed(1)} ${yd.toFixed(1)}`
        uP = `M ${x.toFixed(1)} ${yu.toFixed(1)}`
      } else {
        dP += ` L ${x.toFixed(1)} ${yd.toFixed(1)}`
        dA += ` L ${x.toFixed(1)} ${yd.toFixed(1)}`
        uP += ` L ${x.toFixed(1)} ${yu.toFixed(1)}`
      }
    })
    if (series.length > 1) {
      dA += ` L ${xFor(series.length - 1).toFixed(1)} ${(PAD_T + innerH).toFixed(1)} Z`
    } else {
      dA = ''
    }
    return { downPath: dP, downArea: dA, upPath: uP }
  }, [series, yMaxMbps])

  const hovered = hoverIdx !== null && series[hoverIdx] ? series[hoverIdx] : null

  const filteredDevices = useMemo(() => {
    const q = search.trim().toLowerCase()
    const liveMap = new Map((data?.devices || []).map((d) => [d.mac.toLowerCase(), d]))

    let sourceRows: Array<{
      mac: string
      ip: string
      name: string
      down_bps: number
      up_bps: number
      dispDownBytes: number
      dispUpBytes: number
      dispTotalBytes: number
      online: boolean
    }>

    if (usageSlab === 'session' || !usageData) {
      sourceRows = (data?.devices || []).map((d) => ({
        mac: d.mac,
        ip: d.ip,
        name: d.name,
        down_bps: d.down_bps,
        up_bps: d.up_bps,
        dispDownBytes: d.router_down_bytes,
        dispUpBytes: d.router_up_bytes,
        dispTotalBytes: d.router_down_bytes + d.router_up_bytes,
        online: d.online,
      }))
    } else {
      sourceRows = usageData.devices.map((d) => {
        const live = liveMap.get(d.mac.toLowerCase())
        return {
          mac: d.mac,
          ip: live?.ip || d.ip,
          name: live?.name || d.name,
          down_bps: live?.down_bps ?? d.down_bps,
          up_bps: live?.up_bps ?? d.up_bps,
          dispDownBytes: d.down_bytes,
          dispUpBytes: d.up_bytes,
          dispTotalBytes: d.total_bytes,
          online: live?.online ?? d.online,
        }
      })
    }

    const raw = sourceRows.filter((d) => {
      if (!q) return true
      return `${d.name} ${d.ip} ${d.mac}`.toLowerCase().includes(q)
    })
    const denom = raw.reduce((acc, d) => acc + d.dispTotalBytes, 0)
    const enriched = raw.map((d) => ({
      ...d,
      dispSharePct: denom > 0 ? (d.dispTotalBytes / denom) * 100 : 0,
    }))

    enriched.sort((a, b) => {
      if (sortKey === 'total') return b.dispTotalBytes - a.dispTotalBytes
      if (sortKey === 'down') return b.down_bps - a.down_bps || b.dispDownBytes - a.dispDownBytes
      if (sortKey === 'up') return b.up_bps - a.up_bps || b.dispUpBytes - a.dispUpBytes
      return (b.down_bps + b.up_bps) - (a.down_bps + a.up_bps) || b.dispTotalBytes - a.dispTotalBytes
    })
    return enriched
  }, [data?.devices, usageData, usageSlab, search, sortKey])

  const slabLabel =
    usageSlab === 'session'
      ? isRouter
        ? 'whole session'
        : 'host session'
      : usageSlab === 'custom'
        ? 'custom range'
        : usageSlab

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
      {/* Header */}
      <div className="flex flex-col gap-3 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">Live speed monitor</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              {isRouter
                ? `Whole-network WAN throughput from ${providerName}`
                : 'Showing server interface only — configure a router integration (Xiaomi, OpenWrt, MikroTik, AsusWRT, or SNMP) for WAN traffic'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div
              className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
              role="tablist"
              aria-label="Speed chart time range"
            >
              {RANGES.map((r) => (
                <button
                  key={r}
                  type="button"
                  role="tab"
                  aria-selected={range === r}
                  onClick={() => onRangeChange(r)}
                  className={`rounded-[6px] px-2 py-1 text-[12px] tabular-nums transition-colors cursor-pointer ${
                    range === r
                      ? 'surface-active text-[#ededed]'
                      : 'text-[#85858b] hover:text-[#ededed]'
                  }`}
                >
                  {r}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={() => onNavigate('bandwidth')}
              className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12px] font-medium cursor-pointer"
            >
              Usage view
              <ArrowRight size={12} aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Consumption slab selector */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[12px] text-[#85858b]">Usage slab</span>
          <div
            className="flex flex-wrap items-center gap-0.5 rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
            role="tablist"
            aria-label="Bandwidth consumption slab"
          >
            {USAGE_SLABS.map((s) => (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={usageSlab === s.id}
                onClick={() => {
                  setUsageSlab(s.id)
                  if (s.id === 'custom' && !appliedCustom) {
                    const e = Math.floor(Date.now() / 1000)
                    const st = e - 86400
                    setFromInput(toLocalDatetimeInput(st))
                    setToInput(toLocalDatetimeInput(e))
                    setAppliedCustom({ start: st, end: e })
                  }
                }}
                className={`rounded-[6px] px-2 py-1 text-[12px] tabular-nums transition-colors cursor-pointer ${
                  usageSlab === s.id
                    ? 'surface-active text-[#ededed] font-medium'
                    : 'text-[#85858b] hover:text-[#ededed]'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          {usageSlab === 'custom' && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                const s = Math.floor(new Date(fromInput).getTime() / 1000)
                const en = Math.floor(new Date(toInput).getTime() / 1000)
                if (Number.isFinite(s) && Number.isFinite(en) && en > s) {
                  setAppliedCustom({ start: s, end: en })
                }
              }}
              className="flex flex-wrap items-center gap-2"
            >
              <input
                type="datetime-local"
                aria-label="Custom start"
                value={fromInput}
                onChange={(e) => setFromInput(e.target.value)}
                className="h-7 rounded-[6px] border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2 text-[12px] text-[#ededed]"
              />
              <span className="text-[12px] text-[#85858b]">to</span>
              <input
                type="datetime-local"
                aria-label="Custom end"
                value={toInput}
                onChange={(e) => setToInput(e.target.value)}
                className="h-7 rounded-[6px] border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2 text-[12px] text-[#ededed]"
              />
              <button type="submit" className="btn-primary h-7 rounded-[6px] px-2.5 text-[12px] font-medium cursor-pointer">
                Apply
              </button>
            </form>
          )}
        </div>
      </div>

      {/* Router fallback notice */}
      {data && !isRouter && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-5 py-2.5 border-b border-[rgba(237,237,237,0.08)] bg-[#e5a93c]/6 text-[12px]">
          <div className="flex items-center gap-2 text-[#ededed]">
            <WarningCircle size={15} className="text-[#e5a93c] shrink-0" aria-hidden="true" />
            <span>{data.router_status.message}</span>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="btn-secondary shrink-0 inline-flex h-7 items-center gap-1 rounded-[6px] px-2.5 text-[12px] cursor-pointer"
          >
            Connect router
            <ArrowRight size={12} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* Summary metric row */}
      <div className="grid grid-cols-2 lg:grid-cols-4 divide-y lg:divide-y-0 lg:divide-x divide-[rgba(237,237,237,0.08)] border-b border-[rgba(237,237,237,0.08)]">
        <div className="px-5 py-4">
          <div className="flex items-center gap-1.5 text-[12px] text-[#85858b]">
            <ArrowDown size={12} className="text-[#4cc38a]" aria-hidden="true" />
            Download speed
          </div>
          <div className="mt-1.5 text-[24px] leading-none font-medium tabular-nums text-[#ededed]">
            {formatSpeed(net?.down_bps)}
          </div>
        </div>

        <div className="px-5 py-4">
          <div className="flex items-center gap-1.5 text-[12px] text-[#85858b]">
            <ArrowUp size={12} className="text-[#52a8ff]" aria-hidden="true" />
            Upload speed
          </div>
          <div className="mt-1.5 text-[24px] leading-none font-medium tabular-nums text-[#ededed]">
            {formatSpeed(net?.up_bps)}
          </div>
        </div>

        <div className="px-5 py-4">
          <div className="text-[12px] text-[#85858b]">Combined rate</div>
          <div className="mt-1.5 text-[24px] leading-none font-medium tabular-nums text-[#ededed]">
            {formatSpeed(combinedBps)}
          </div>
          <div className="mt-2 flex items-center gap-2 text-[11px] tabular-nums text-[#85858b]">
            <div className="flex-1 h-1 rounded-full bg-[#232325] overflow-hidden">
              <div
                className="h-full rounded-full bg-[#4cc38a] transition-[width] duration-300"
                style={{ width: `${Math.max(net?.down_bps ? 1.5 : 0, utilPct)}%` }}
              />
            </div>
            <span>{utilPct.toFixed(1)}% of {net?.capacity_mbps || 200}M</span>
          </div>
        </div>

        <div className="px-5 py-4">
          <div className="text-[12px] text-[#85858b]">Total consumed ({slabLabel})</div>
          <div className="mt-1.5 text-[24px] leading-none font-medium tabular-nums text-[#ededed]">
            {formatBytes(totalAll)}
          </div>
          <div className="mt-2 text-[11px] tabular-nums text-[#85858b]">
            ↓ {formatBytes(totalDown)} · ↑ {formatBytes(totalUp)}
          </div>
        </div>
      </div>

      {/* Throughput chart */}
      <div className="px-5 pt-4 pb-3 border-b border-[rgba(237,237,237,0.08)]">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2 text-[12px]">
          <div className="flex items-center gap-5 tabular-nums">
            <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
              <svg width="16" height="6" aria-hidden="true">
                <line x1="0" y1="3" x2="16" y2="3" stroke="#4cc38a" strokeWidth="2" />
              </svg>
              Download <span className="text-[#ededed]">{formatSpeed(hovered ? hovered.down_bps : net?.down_bps)}</span>
            </span>
            <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
              <svg width="16" height="6" aria-hidden="true">
                <line x1="0" y1="3" x2="16" y2="3" stroke="#52a8ff" strokeWidth="1.75" strokeDasharray="5 3" />
              </svg>
              Upload <span className="text-[#ededed]">{formatSpeed(hovered ? hovered.up_bps : net?.up_bps)}</span>
            </span>
          </div>
          {hovered && (
            <span className="tabular-nums text-[#85858b]">
              {formatShortTime(hovered.ts, range)} · Total {formatSpeed(hovered.down_bps + hovered.up_bps)}
            </span>
          )}
        </div>

        {loading && series.length === 0 ? (
          <div className="h-[220px] skeleton w-full" />
        ) : series.length === 0 ? (
          <div className="h-[220px] flex items-center justify-center rounded-lg border border-dashed border-[rgba(237,237,237,0.12)] text-[13px] text-[#85858b]">
            Collecting live speed samples
          </div>
        ) : (
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="w-full h-auto block select-none"
            role="img"
            aria-label="Live network download and upload speed chart"
            onMouseLeave={() => setHoverIdx(null)}
            onMouseMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect()
              const relX = ((e.clientX - rect.left) / rect.width) * W
              const clamped = Math.max(PAD_L, Math.min(W - PAD_R, relX))
              const idx = Math.round(((clamped - PAD_L) / innerW) * (series.length - 1))
              setHoverIdx(Math.max(0, Math.min(series.length - 1, idx)))
            }}
          >
            <defs>
              <linearGradient id="dlArea" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#4cc38a" stopOpacity="0.16" />
                <stop offset="100%" stopColor="#4cc38a" stopOpacity="0" />
              </linearGradient>
            </defs>

            {yTicks.map((val) => {
              const y = PAD_T + innerH - (val / yMaxMbps) * innerH
              return (
                <g key={val}>
                  <line
                    x1={PAD_L}
                    y1={y}
                    x2={W - PAD_R}
                    y2={y}
                    stroke="rgba(237,237,237,0.06)"
                    strokeWidth="1"
                  />
                  <text
                    x={PAD_L - 8}
                    y={y + 3.5}
                    textAnchor="end"
                    fill="#85858b"
                    fontSize="10"
                    fontFamily="var(--font-sans)"
                  >
                    {val < 10 ? `${val.toFixed(1)}M` : `${Math.round(val)}M`}
                  </text>
                </g>
              )
            })}

            {xTickIndices.map((idx) => (
              <text
                key={idx}
                x={xFor(idx)}
                y={H - 8}
                textAnchor="middle"
                fill="#85858b"
                fontSize="10"
                fontFamily="var(--font-sans)"
              >
                {formatShortTime(series[idx].ts, range)}
              </text>
            ))}

            {downArea && <path d={downArea} fill="url(#dlArea)" />}
            {downPath && (
              <path
                d={downPath}
                fill="none"
                stroke="#4cc38a"
                strokeWidth="2"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}
            {upPath && (
              <path
                d={upPath}
                fill="none"
                stroke="#52a8ff"
                strokeWidth="1.75"
                strokeDasharray="5 3"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            )}

            {hoverIdx !== null && series[hoverIdx] && (
              <line
                x1={xFor(hoverIdx)}
                y1={PAD_T}
                x2={xFor(hoverIdx)}
                y2={PAD_T + innerH}
                stroke="rgba(237,237,237,0.22)"
                strokeWidth="1"
              />
            )}
          </svg>
        )}
      </div>

      {/* Per-device live speed & consumption table */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 px-5 py-3 border-b border-[rgba(237,237,237,0.08)]">
        <div className="text-[13px] font-medium text-[#ededed]">
          Per-device bandwidth ({filteredDevices.length}) · {slabLabel}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <MagnifyingGlass
              size={14}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#85858b]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter devices"
              aria-label="Filter device bandwidth table"
              className="h-8 w-44 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>
          <select
            aria-label="Sort devices by"
            value={sortKey}
            onChange={(e) => setSortKey(e.target.value as SortKey)}
            className="h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
          >
            <option value="speed">Sort: live speed</option>
            <option value="total">Sort: total consumed</option>
            <option value="down">Sort: download speed</option>
            <option value="up">Sort: upload speed</option>
          </select>
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead className="bg-[#141415]/60 text-[12px] text-[#85858b]">
            <tr>
              <th className="px-5 py-2.5 font-normal">Device</th>
              <th className="px-5 py-2.5 font-normal text-right">Download</th>
              <th className="px-5 py-2.5 font-normal text-right">Upload</th>
              <th className="px-5 py-2.5 font-normal text-right">Down / up total</th>
              <th className="px-5 py-2.5 font-normal text-right w-56">Consumed</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[rgba(237,237,237,0.06)]">
            {filteredDevices.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-8 text-center text-[#85858b]">
                  No device traffic reported for this slab
                </td>
              </tr>
            ) : (
              filteredDevices.map((d) => {
                const sub = d.ip && d.ip !== d.name ? d.ip : d.mac && d.mac !== d.name ? d.mac : ''
                return (
                  <tr key={d.mac} className="hover:bg-[#232325]/55 transition-colors">
                    <td className="px-5 py-2.5 whitespace-nowrap">
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                            d.down_bps + d.up_bps > 10_000
                              ? 'bg-[#4cc38a]'
                              : d.online
                                ? 'bg-[#85858b]'
                                : 'bg-[#525257]'
                          }`}
                          aria-hidden="true"
                        />
                        <span className="font-medium text-[#ededed]">{d.name}</span>
                      </div>
                      {sub && <div className="text-[12px] tabular-nums text-[#85858b] pl-3.5">{sub}</div>}
                    </td>
                    <td
                      className={`px-5 py-2.5 text-right tabular-nums whitespace-nowrap ${
                        d.down_bps > 1000 ? 'text-[#4cc38a]' : 'text-[#85858b]'
                      }`}
                    >
                      {formatSpeed(d.down_bps)}
                    </td>
                    <td
                      className={`px-5 py-2.5 text-right tabular-nums whitespace-nowrap ${
                        d.up_bps > 1000 ? 'text-[#52a8ff]' : 'text-[#85858b]'
                      }`}
                    >
                      {formatSpeed(d.up_bps)}
                    </td>
                    <td className="px-5 py-2.5 text-right tabular-nums text-[12px] text-[#a1a1a6] whitespace-nowrap">
                      ↓ {formatBytes(d.dispDownBytes)} · ↑ {formatBytes(d.dispUpBytes)}
                    </td>
                    <td className="px-5 py-2.5 text-right whitespace-nowrap">
                      <div className="inline-flex items-center justify-end gap-2.5 w-full tabular-nums">
                        <div className="hidden sm:block w-16 h-1 rounded-full bg-[#232325] overflow-hidden">
                          <div
                            className="h-full rounded-full bg-[#a1a1a6]"
                            style={{ width: `${Math.max(d.dispTotalBytes > 0 ? 2 : 0, Math.min(100, d.dispSharePct))}%` }}
                          />
                        </div>
                        <span className="text-[#ededed] w-20 text-right">
                          {formatBytes(d.dispTotalBytes)}
                        </span>
                        <span className="text-[11px] text-[#85858b] w-10 text-right">
                          {d.dispSharePct.toFixed(0)}%
                        </span>
                      </div>
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
