import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ArrowsClockwise,
  Cpu,
  Desktop,
  DeviceMobile,
  HardDrives,
  Laptop,
  MagnifyingGlass,
  WifiHigh,
} from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type { DeviceActiveServices, DeviceBandwidth, DeviceInfo } from '../types'
import { deviceDisplayName, formatBytes, formatRelativeTime, formatSpeed } from '../lib/format'
import { DeviceDrawer } from '../components/DeviceDrawer'

const TAG_FILTERS = ['All', 'Servers', 'Workstations', 'Mobile', 'IoT', 'VPN Peers', 'Infrastructure', 'Unknown']

function DeviceIcon({ icon }: { icon: string }) {
  const props = { size: 16, className: 'text-[#85858b]', 'aria-hidden': true as const }
  switch (icon) {
    case 'server':
      return <HardDrives {...props} />
    case 'router':
      return <WifiHigh {...props} />
    case 'laptop':
      return <Laptop {...props} />
    case 'phone':
      return <DeviceMobile {...props} />
    case 'iot':
      return <Cpu {...props} />
    default:
      return <Desktop {...props} />
  }
}

export function DevicesPage({
  onCountChange,
  bandwidthDevices = [],
  activeDevices = [],
  initialSelectedId = null,
  onClearInitialSelected,
  onManageBlocking,
}: {
  onCountChange?: () => void
  bandwidthDevices?: DeviceBandwidth[]
  activeDevices?: DeviceActiveServices[]
  initialSelectedId?: number | null
  onClearInitialSelected?: () => void
  onManageBlocking?: (deviceId: number) => void
}) {
  const [devices, setDevices] = useState<DeviceInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [scanning, setScanning] = useState(false)
  const [syncingNames, setSyncingNames] = useState(false)
  const [scanMsg, setScanMsg] = useState('')
  const [error, setError] = useState('')

  const [tagFilter, setTagFilter] = useState('All')
  const [search, setSearch] = useState('')
  const [onlyNew, setOnlyNew] = useState(false)
  const [onlyBypass, setOnlyBypass] = useState(false)
  const [selected, setSelected] = useState<DeviceInfo | null>(null)

  useEffect(() => {
    if (!initialSelectedId || devices.length === 0) return
    const found = devices.find((d) => d.id === initialSelectedId)
    if (found) {
      setSelected(found)
      onClearInitialSelected?.()
    }
  }, [initialSelectedId, devices, onClearInitialSelected])

  const loadDevices = useCallback(async () => {
    try {
      const res = await apiFetch<{ devices: DeviceInfo[] }>('/api/devices')
      setDevices(res.devices)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load devices')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadDevices()
  }, [loadDevices])

  const handleScan = async () => {
    setScanning(true)
    setScanMsg('')
    try {
      const res = await apiFetch<{ status: string; discovered: number; new_devices: number }>('/api/devices/scan', {
        method: 'POST',
      })
      setScanMsg(`${res.discovered} active, ${res.new_devices} new`)
      await loadDevices()
      onCountChange?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Scan failed')
    } finally {
      setScanning(false)
    }
  }

  const handleSyncRouterNames = async () => {
    setSyncingNames(true)
    setScanMsg('')
    setError('')
    try {
      const res = await apiFetch<{ ok: boolean; updated: number; message: string }>('/api/devices/sync-router-names', {
        method: 'POST',
      })
      setScanMsg(`Synced ${res.updated} device names`)
      await loadDevices()
      onCountChange?.()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Router name sync failed')
    } finally {
      setSyncingNames(false)
    }
  }

  const activeLookup = useMemo(() => {
    const byIp = new Map<string, DeviceActiveServices>()
    for (const a of activeDevices) {
      byIp.set(a.client_ip, a)
    }
    return byIp
  }, [activeDevices])

  const bwLookup = useMemo(() => {
    const byMac = new Map<string, DeviceBandwidth>()
    const byIp = new Map<string, DeviceBandwidth>()
    for (const b of bandwidthDevices) {
      if (b.mac) byMac.set(b.mac.toLowerCase(), b)
      if (b.ip) byIp.set(b.ip, b)
    }
    return { byMac, byIp }
  }, [bandwidthDevices])

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return devices.filter((d) => {
      if (tagFilter !== 'All' && d.tag !== tagFilter) return false
      if (onlyNew && d.is_known === 1) return false
      if (onlyBypass && !d.dns_bypass) return false
      if (q) {
        const hay = `${d.custom_name} ${d.hostname} ${d.ip} ${d.mac} ${d.vendor} ${d.tag}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
  }, [devices, tagFilter, onlyNew, onlyBypass, search])

  return (
    <div className="space-y-4">
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-3 flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2.5 flex-1">
          <div className="relative min-w-[200px] flex-1 max-w-xs">
            <MagnifyingGlass
              size={15}
              className="absolute left-3 top-1/2 -translate-y-1/2 text-[#85858b]"
              aria-hidden="true"
            />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name, IP, MAC, vendor"
              aria-label="Search devices"
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-9 pr-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>

          <select
            aria-label="Filter by group tag"
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            className="h-9 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-3 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
          >
            {TAG_FILTERS.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>

          <label className="inline-flex h-9 items-center gap-2 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-3 text-[12px] text-[#a1a1a6] cursor-pointer">
            <input
              type="checkbox"
              checked={onlyNew}
              onChange={(e) => setOnlyNew(e.target.checked)}
              className="rounded border-[rgba(237,237,237,0.2)]"
            />
            Unknown only
          </label>
          <label className="inline-flex h-9 items-center gap-2 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-3 text-[12px] text-[#a1a1a6] cursor-pointer">
            <input
              type="checkbox"
              checked={onlyBypass}
              onChange={(e) => setOnlyBypass(e.target.checked)}
              className="rounded border-[rgba(237,237,237,0.2)]"
            />
            DNS bypass
          </label>
        </div>

        <div className="flex items-center gap-2.5">
          {scanMsg && <span className="text-[12px] font-mono-data text-[#4cc38a]">{scanMsg}</span>}
          <button
            type="button"
            onClick={handleSyncRouterNames}
            disabled={syncingNames}
            className="btn-secondary inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
          >
            {syncingNames ? 'Syncing' : 'Sync router names'}
          </button>
          <button
            type="button"
            onClick={handleScan}
            disabled={scanning}
            className="btn-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
          >
            <ArrowsClockwise size={14} className={scanning ? 'animate-spin' : ''} aria-hidden="true" />
            {scanning ? 'Scanning' : 'Scan network'}
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-[#e5484d]/30 bg-[#e5484d]/10 px-4 py-2.5 text-[13px] text-[#f2a2a4]">
          {error}
        </div>
      )}

      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-[#141415]/60 text-[12px] text-[#85858b]">
              <tr>
                <th className="px-5 py-2.5 font-normal">Device</th>
                <th className="px-5 py-2.5 font-normal">IP / MAC</th>
                <th className="px-5 py-2.5 font-normal">Connection</th>
                <th className="px-5 py-2.5 font-normal">Group</th>
                <th className="px-5 py-2.5 font-normal">Active now</th>
                <th className="px-5 py-2.5 font-normal text-right">Speed</th>
                <th className="px-5 py-2.5 font-normal text-right">Consumed</th>
                <th className="px-5 py-2.5 font-normal">Status</th>
                <th className="px-5 py-2.5 font-normal text-right">Last seen</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[rgba(237,237,237,0.06)]">
              {loading ? (
                Array.from({ length: 6 }).map((_, i) => (
                  <tr key={i}>
                    <td colSpan={9} className="px-5 py-3">
                      <div className="h-5 skeleton w-full" />
                    </td>
                  </tr>
                ))
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-5 py-12 text-center text-[#85858b]">
                    No devices match the current filters
                  </td>
                </tr>
              ) : (
                filtered.map((d) => {
                  const bw =
                    (d.mac ? bwLookup.byMac.get(d.mac.toLowerCase()) : undefined) ||
                    bwLookup.byIp.get(d.ip)
                  const act = activeLookup.get(d.ip)
                  const bwTotal = bw ? bw.router_down_bytes + bw.router_up_bytes : 0
                  const connType = bw?.conn_type || d.conn_type || ''
                  const signal = bw?.signal ?? d.signal ?? null
                  const wanAllowed = bw?.wan_allowed ?? d.wan_allowed ?? true
                  const dnsBypass = bw?.dns_bypass ?? d.dns_bypass ?? false
                  const bandLabel =
                    connType === 'wifi_5g'
                      ? '5 GHz'
                      : connType === 'wifi_2g'
                        ? '2.4 GHz'
                        : connType === 'wifi_guest'
                          ? 'Guest'
                          : connType === 'ethernet'
                            ? 'Ethernet'
                            : '—'
                  const weakSig = signal !== null && signal < 45
                  return (
                  <tr
                    key={d.id}
                    onClick={() => setSelected(d)}
                    className="hover:bg-[#232325]/60 transition-colors cursor-pointer"
                  >
                    <td className="px-5 py-3">
                      <div className="flex items-center gap-3">
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415]">
                          <DeviceIcon icon={d.icon} />
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-medium text-[#ededed] truncate">{deviceDisplayName(d)}</span>
                            {d.is_known === 0 && (
                              <span className="rounded-[4px] bg-[#e5a93c]/15 px-1.5 py-0.5 text-[11px] font-medium text-[#e5a93c]">
                                New
                              </span>
                            )}
                            {!wanAllowed && (
                              <span className="rounded-[4px] bg-[#e5484d]/15 px-1.5 py-0.5 text-[11px] font-medium text-[#e5484d]">
                                Paused
                              </span>
                            )}
                            {dnsBypass && (
                              <span
                                title={d.dns_bypass_reason || 'Active traffic with zero AdGuard DNS queries'}
                                className="rounded-[4px] bg-[#e5a93c]/15 px-1.5 py-0.5 text-[11px] font-medium text-[#e5a93c]"
                              >
                                DNS bypass
                              </span>
                            )}
                          </div>
                          {d.static_ip_label && (
                            <div className="text-[12px] text-[#85858b]">{d.static_ip_label}</div>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-5 py-3 font-mono-data whitespace-nowrap">
                      <div className="text-[#ededed]">{d.ip}</div>
                      <div className="text-[12px] text-[#85858b]">{d.mac || '—'}</div>
                    </td>
                    <td className="px-5 py-3 whitespace-nowrap text-[12px] tabular-nums">
                      <div className="text-[#a1a1a6]">{bandLabel}</div>
                      {signal !== null && (
                        <div className={weakSig ? 'text-[#e5a93c]' : 'text-[#85858b]'}>
                          {signal}% signal
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3">
                      <span className="rounded-[6px] border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2 py-0.5 text-[12px] text-[#a1a1a6]">
                        {d.tag}
                      </span>
                    </td>
                    <td className="px-5 py-3">
                      {act && (act.services.length > 0 || act.last_domain) ? (
                        <div className="space-y-1 max-w-[260px]">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {act.services.slice(0, 2).map((s) => (
                              <span
                                key={`${s.service_name}-${s.category}`}
                                title={s.top_domain || s.service_name}
                                className={`inline-flex items-center gap-1.5 rounded-[6px] border px-1.5 py-0.5 text-[12px] ${
                                  s.is_live && !s.background
                                    ? 'border-[#4cc38a]/30 bg-[#4cc38a]/10 text-[#ededed]'
                                    : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6]'
                                }`}
                              >
                                <span
                                  className={`h-1.5 w-1.5 rounded-full ${
                                    s.is_live && !s.background ? 'bg-[#4cc38a]' : 'bg-[#85858b]'
                                  }`}
                                  aria-hidden="true"
                                />
                                {s.service_name}
                              </span>
                            ))}
                          </div>
                          {act.last_domain && (
                            <div className="text-[11px] text-[#85858b] truncate" title={act.last_domain}>
                              {act.last_domain}
                            </div>
                          )}
                        </div>
                      ) : (
                        <span className="text-[12px] text-[#85858b]">Idle</span>
                      )}
                    </td>
                    <td className="px-5 py-3 text-right font-mono-data text-[12px] whitespace-nowrap">
                      {bw ? (
                        <>
                          <span className={bw.down_bps > 1000 ? 'text-[#4cc38a]' : 'text-[#85858b]'}>
                            ↓ {formatSpeed(bw.down_bps)}
                          </span>
                          <span className="text-[#525257] mx-1.5">·</span>
                          <span className={bw.up_bps > 1000 ? 'text-[#52a8ff]' : 'text-[#85858b]'}>
                            ↑ {formatSpeed(bw.up_bps)}
                          </span>
                        </>
                      ) : (
                        <span className="text-[#85858b]">—</span>
                      )}
                    </td>
                    <td className="px-5 py-3 text-right font-mono-data text-[12px] text-[#ededed] whitespace-nowrap">
                      {bwTotal > 0 ? formatBytes(bwTotal) : '—'}
                    </td>
                    <td className="px-5 py-3 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center gap-2 text-[12px] ${
                          d.is_online ? 'text-[#4cc38a]' : 'text-[#85858b]'
                        }`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${d.is_online ? 'bg-[#4cc38a]' : 'bg-[#525257]'}`}
                          aria-hidden="true"
                        />
                        {d.is_online ? 'Online' : 'Offline'}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-right font-mono-data text-[#85858b] whitespace-nowrap">
                      {formatRelativeTime(d.last_seen)}
                    </td>
                  </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      <DeviceDrawer
        device={selected}
        activeServices={selected ? activeLookup.get(selected.ip)?.services || [] : []}
        lastDomain={selected ? activeLookup.get(selected.ip)?.last_domain || '' : ''}
        onClose={() => setSelected(null)}
        onManageBlocking={onManageBlocking}
        onUpdated={(updated) => {
          setDevices((prev) => prev.map((x) => (x.id === updated.id ? updated : x)))
          setSelected(updated)
          onCountChange?.()
        }}
      />
    </div>
  )
}
