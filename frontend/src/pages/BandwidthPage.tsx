import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { DownloadSimple, MagnifyingGlass, WarningCircle } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type { BandwidthUsageResponse, DeviceBandwidth, TabId, UsageSlab } from '../types'
import { formatBytes, formatDateTime, formatDuration, formatSpeed } from '../lib/format'
import { UsageBarChart } from '../components/UsageBarChart'
import { SpeedtestPanel } from '../components/SpeedtestPanel'

const SLABS: Array<{ id: UsageSlab; label: string }> = [
  { id: 'session', label: 'Whole session' },
  { id: '1h', label: '1h' },
  { id: '3h', label: '3h' },
  { id: '6h', label: '6h' },
  { id: '12h', label: '12h' },
  { id: '1d', label: '1d' },
  { id: '1w', label: '1w' },
  { id: '1m', label: '1m' },
  { id: 'custom', label: 'Custom' },
]

function toLocalDatetimeInput(ts: number): string {
  const d = new Date(ts * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

interface BandwidthPageProps {
  livePaused: boolean
  liveDevices: DeviceBandwidth[]
  onNavigate: (tab: TabId) => void
}

export function BandwidthPage({ livePaused, liveDevices, onNavigate }: BandwidthPageProps) {
  const [slab, setSlab] = useState<UsageSlab>('session')
  const [fromInput, setFromInput] = useState(() => toLocalDatetimeInput(Math.floor(Date.now() / 1000) - 86400))
  const [toInput, setToInput] = useState(() => toLocalDatetimeInput(Math.floor(Date.now() / 1000)))
  const [appliedRange, setAppliedRange] = useState<{ start: number; end: number } | null>(null)

  const [data, setData] = useState<BandwidthUsageResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<'total' | 'down' | 'up' | 'speed'>('total')

  const fetchUsage = useCallback(async () => {
    try {
      const qs = new URLSearchParams({ slab })
      if (slab === 'custom') {
        const range = appliedRange
        if (!range) return
        qs.set('start', String(range.start))
        qs.set('end', String(range.end))
      }
      const res = await apiFetch<BandwidthUsageResponse>(`/api/bandwidth/usage?${qs.toString()}`)
      setData(res)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load bandwidth usage')
    } finally {
      setLoading(false)
    }
  }, [slab, appliedRange])

  useEffect(() => {
    setLoading(true)
    fetchUsage()
  }, [fetchUsage])

  useEffect(() => {
    if (livePaused || slab === 'custom') return
    const id = setInterval(fetchUsage, 15000)
    return () => clearInterval(id)
  }, [livePaused, slab, fetchUsage])

  const applyCustom = (e: React.FormEvent) => {
    e.preventDefault()
    const start = Math.floor(new Date(fromInput).getTime() / 1000)
    const end = Math.floor(new Date(toInput).getTime() / 1000)
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
      setError('End date and time must be after start date and time')
      return
    }
    setError('')
    setAppliedRange({ start, end })
  }

  const applyPreset = (preset: 'today' | 'yesterday') => {
    const now = new Date()
    const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000
    if (preset === 'today') {
      const s = Math.floor(startOfToday)
      const e = Math.floor(Date.now() / 1000)
      setFromInput(toLocalDatetimeInput(s))
      setToInput(toLocalDatetimeInput(e))
      setAppliedRange({ start: s, end: e })
    } else {
      const s = Math.floor(startOfToday - 86400)
      const e = Math.floor(startOfToday)
      setFromInput(toLocalDatetimeInput(s))
      setToInput(toLocalDatetimeInput(e))
      setAppliedRange({ start: s, end: e })
    }
  }

  const liveByMac = useMemo(() => {
    const m = new Map<string, DeviceBandwidth>()
    for (const d of liveDevices) {
      if (d.mac) m.set(d.mac.toLowerCase(), d)
    }
    return m
  }, [liveDevices])

  const filteredDevices = useMemo(() => {
    const q = search.trim().toLowerCase()
    const list = (data?.devices || []).map((d) => {
      const live = slab !== 'custom' ? liveByMac.get(d.mac.toLowerCase()) : undefined
      return live ? { ...d, down_bps: live.down_bps, up_bps: live.up_bps, online: live.online } : d
    })
    const out = list.filter((d) => {
      if (!q) return true
      return `${d.name} ${d.ip} ${d.mac}`.toLowerCase().includes(q)
    })
    out.sort((a, b) => {
      if (sortKey === 'down') return b.down_bytes - a.down_bytes
      if (sortKey === 'up') return b.up_bytes - a.up_bytes
      if (sortKey === 'speed') return b.down_bps + b.up_bps - (a.down_bps + a.up_bps) || b.total_bytes - a.total_bytes
      return b.total_bytes - a.total_bytes
    })
    return out
  }, [data?.devices, liveByMac, search, sortKey, slab])

  const exportCsv = () => {
    if (!data) return
    const lines = [
      'Device,IP,MAC,Downloaded (bytes),Uploaded (bytes),Total (bytes),Share (%)',
      ...filteredDevices.map(
        (d) =>
          `"${(d.name || '').replace(/"/g, '""')}",${d.ip},${d.mac},${d.down_bytes},${d.up_bytes},${d.total_bytes},${d.share_pct}`,
      ),
    ]
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `kinetix-bandwidth-${slab}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const net = data?.network
  const isRouter = Boolean(data?.source && data.source !== 'host_interface')
  const providerName = data?.router_status?.provider_name || 'router'

  return (
    <div className="space-y-6">
      {/* Slab & custom range selector */}
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div
            className="flex flex-wrap items-center gap-1 rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
            role="tablist"
            aria-label="Bandwidth usage time slab"
          >
            {SLABS.map((s) => (
              <button
                key={s.id}
                type="button"
                role="tab"
                aria-selected={slab === s.id}
                onClick={() => {
                  setSlab(s.id)
                  if (s.id === 'custom' && !appliedRange) {
                    const e = Math.floor(Date.now() / 1000)
                    const st = e - 86400
                    setFromInput(toLocalDatetimeInput(st))
                    setToInput(toLocalDatetimeInput(e))
                    setAppliedRange({ start: st, end: e })
                  }
                }}
                className={`rounded-[6px] px-2.5 py-1.5 text-[12px] transition-colors cursor-pointer ${
                  slab === s.id
                    ? 'surface-active text-[#ededed] font-medium'
                    : 'text-[#85858b] hover:text-[#ededed]'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={exportCsv}
            disabled={!data || filteredDevices.length === 0}
            className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium disabled:opacity-50 cursor-pointer"
          >
            <DownloadSimple size={14} aria-hidden="true" />
            Export CSV
          </button>
        </div>

        {slab === 'custom' && (
          <form onSubmit={applyCustom} className="flex flex-wrap items-end gap-2.5 pt-2 border-t border-[rgba(237,237,237,0.06)]">
            <div>
              <label htmlFor="bw-from" className="block text-[12px] text-[#85858b] mb-1">From</label>
              <input
                id="bw-from"
                type="datetime-local"
                value={fromInput}
                onChange={(e) => setFromInput(e.target.value)}
                className="h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[12px] text-[#ededed] tabular-nums"
              />
            </div>
            <div>
              <label htmlFor="bw-to" className="block text-[12px] text-[#85858b] mb-1">To</label>
              <input
                id="bw-to"
                type="datetime-local"
                value={toInput}
                onChange={(e) => setToInput(e.target.value)}
                className="h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[12px] text-[#ededed] tabular-nums"
              />
            </div>
            <button type="submit" className="btn-primary h-9 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer">
              Apply
            </button>
            <button
              type="button"
              onClick={() => applyPreset('today')}
              className="btn-secondary h-9 rounded-lg px-3 text-[12px] cursor-pointer"
            >
              Today
            </button>
            <button
              type="button"
              onClick={() => applyPreset('yesterday')}
              className="btn-secondary h-9 rounded-lg px-3 text-[12px] cursor-pointer"
            >
              Yesterday
            </button>
          </form>
        )}

        {data && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-[#85858b] tabular-nums">
            <span>
              {data.label}: {formatDateTime(data.start_ts)} to {formatDateTime(data.end_ts)}
            </span>
            <span>
              {isRouter ? `Source: ${providerName}` : 'Source: Server interface only'}
            </span>
          </div>
        )}
      </div>

      {data && !isRouter && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-xl border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-3 text-[12px]">
          <div className="flex items-center gap-2 text-[#ededed]">
            <WarningCircle size={15} className="text-[#e5a93c] shrink-0" aria-hidden="true" />
            <span>Configure a router integration (Xiaomi, OpenWrt, MikroTik, AsusWRT, or SNMP) in Events and settings for whole-network history</span>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="btn-secondary shrink-0 h-7 rounded-[6px] px-2.5 text-[12px] cursor-pointer"
          >
            Open settings
          </button>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-[#e5484d]/30 bg-[#e5484d]/10 px-4 py-2.5 text-[13px] text-[#f2a2a4]">
          {error}
        </div>
      )}

      {/* Four numbers-only summary tiles */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Total consumed</div>
          {loading && !data ? (
            <div className="mt-3 h-8 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium text-[#ededed] tabular-nums">
                {formatBytes(net?.total_bytes)}
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b] tabular-nums">
                {slab === 'session' && data?.session_uptime_sec
                  ? `Session uptime ${formatDuration(data.session_uptime_sec)}`
                  : data?.label || 'Selected window'}
              </div>
            </>
          )}
        </div>

        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Downloaded</div>
          {loading && !data ? (
            <div className="mt-3 h-8 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium text-[#4cc38a] tabular-nums">
                {formatBytes(net?.down_bytes)}
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b] tabular-nums">
                Avg {formatSpeed(net?.avg_down_bps)}
              </div>
            </>
          )}
        </div>

        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Uploaded</div>
          {loading && !data ? (
            <div className="mt-3 h-8 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium text-[#52a8ff] tabular-nums">
                {formatBytes(net?.up_bytes)}
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b] tabular-nums">
                Avg {formatSpeed(net?.avg_up_bps)}
              </div>
            </>
          )}
        </div>

        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Peak speed</div>
          {loading && !data ? (
            <div className="mt-3 h-8 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium text-[#ededed] tabular-nums">
                {formatSpeed(net?.peak_down_bps)}
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b] tabular-nums">
                Peak upload {formatSpeed(net?.peak_up_bps)}
              </div>
            </>
          )}
        </div>
      </div>

      {/* Stacked bar timeline chart */}
      <UsageBarChart
        buckets={data?.buckets || []}
        bucketSec={data?.bucket_sec || 3600}
        loading={loading}
      />

      {/* Per-device breakdown table */}
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">
              Per-device usage ({filteredDevices.length})
            </h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              {slab === 'session'
                ? 'Cumulative bytes reported by the router since this session began'
                : 'Hourly tracked bytes per device inside the selected window (retained 90 days)'}
            </p>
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
                aria-label="Filter devices in usage table"
                className="h-8 w-44 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
            <select
              aria-label="Sort device usage by"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value as 'total' | 'down' | 'up' | 'speed')}
              className="h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed]"
            >
              <option value="total">Sort: total consumed</option>
              <option value="down">Sort: downloaded</option>
              <option value="up">Sort: uploaded</option>
              <option value="speed">Sort: live speed</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-[#141415]/60 text-[12px] text-[#85858b]">
              <tr>
                <th className="px-5 py-2.5 font-normal">Device</th>
                <th className="px-5 py-2.5 font-normal text-right">Live speed</th>
                <th className="px-5 py-2.5 font-normal text-right">Downloaded</th>
                <th className="px-5 py-2.5 font-normal text-right">Uploaded</th>
                <th className="px-5 py-2.5 font-normal text-right w-60">Total consumed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[rgba(237,237,237,0.06)]">
              {loading && !data ? (
                Array.from({ length: 6 }).map((_, i) => (
                  <tr key={i}>
                    <td colSpan={5} className="px-5 py-3">
                      <div className="h-5 skeleton w-full" />
                    </td>
                  </tr>
                ))
              ) : filteredDevices.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-center text-[#85858b]">
                    No device usage recorded for this time window yet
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
                        {sub && <div className="text-[12px] text-[#85858b] pl-3.5 tabular-nums">{sub}</div>}
                      </td>
                      <td className="px-5 py-2.5 text-right text-[12px] tabular-nums whitespace-nowrap">
                        {d.down_bps > 1000 || d.up_bps > 1000 ? (
                          <>
                            <span className={d.down_bps > 1000 ? 'text-[#4cc38a]' : 'text-[#85858b]'}>
                              ↓ {formatSpeed(d.down_bps)}
                            </span>
                            <span className="text-[#525257] mx-1.5">·</span>
                            <span className={d.up_bps > 1000 ? 'text-[#52a8ff]' : 'text-[#85858b]'}>
                              ↑ {formatSpeed(d.up_bps)}
                            </span>
                          </>
                        ) : (
                          <span className="text-[#85858b]">Idle</span>
                        )}
                      </td>
                      <td className="px-5 py-2.5 text-right text-[#4cc38a] tabular-nums whitespace-nowrap">
                        {formatBytes(d.down_bytes)}
                      </td>
                      <td className="px-5 py-2.5 text-right text-[#52a8ff] tabular-nums whitespace-nowrap">
                        {formatBytes(d.up_bytes)}
                      </td>
                      <td className="px-5 py-2.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center justify-end gap-2.5 w-full tabular-nums">
                          <div className="hidden sm:block w-16 h-1 rounded-full bg-[#232325] overflow-hidden">
                            <div
                              className="h-full rounded-full bg-[#a1a1a6]"
                              style={{ width: `${Math.max(d.total_bytes > 0 ? 2 : 0, Math.min(100, d.share_pct))}%` }}
                            />
                          </div>
                          <span className="text-[#ededed] font-medium w-20 text-right">
                            {formatBytes(d.total_bytes)}
                          </span>
                          <span className="text-[11px] text-[#85858b] w-10 text-right">
                            {d.share_pct.toFixed(0)}%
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

      <SpeedtestPanel />
    </div>
  )
}
