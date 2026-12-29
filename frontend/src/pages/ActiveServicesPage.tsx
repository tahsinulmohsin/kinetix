import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { MagnifyingGlass, WarningCircle } from '@phosphor-icons/react'
import { apiFetch, buildWsUrl } from '../lib/api'
import type {
  ActiveByDeviceResponse,
  ActivityItem,
  ActivitySummary,
  AdGuardStatus,
  DeviceActiveServices,
  TabId,
} from '../types'
import { formatRelativeTime } from '../lib/format'
import { ActiveByDevicePanel } from '../components/ActiveByDevicePanel'

interface ActiveServicesPageProps {
  livePaused: boolean
  onNavigate: (tab: TabId) => void
  initialSearch?: string
  onClearInitialSearch?: () => void
}

export function ActiveServicesPage({
  livePaused,
  onNavigate,
  initialSearch = '',
  onClearInitialSearch,
}: ActiveServicesPageProps) {
  const [items, setItems] = useState<ActivityItem[]>([])
  const [byDevice, setByDevice] = useState<DeviceActiveServices[]>([])
  const [windowSec, setWindowSec] = useState(300)
  const [includeBg, setIncludeBg] = useState(false)
  const [byDevLoading, setByDevLoading] = useState(true)
  const lastByDevFetchRef = useRef(0)

  const [categories, setCategories] = useState<string[]>([])
  const [summary, setSummary] = useState<ActivitySummary>({ total_hits: 0, allowed_hits: 0, blocked_hits: 0 })
  const [adguard, setAdguard] = useState<AdGuardStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [deviceFilter, setDeviceFilter] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('All')
  const [statusFilter, setStatusFilter] = useState<'all' | 'allowed' | 'blocked'>('all')
  const [search, setSearch] = useState('')
  const [ruleBusy, setRuleBusy] = useState<string>('')
  const [ruleNotice, setRuleNotice] = useState('')

  useEffect(() => {
    if (!initialSearch) return
    setSearch(initialSearch)
    onClearInitialSearch?.()
  }, [initialSearch, onClearInitialSearch])

  const applyDomainRule = async (domain: string, action: 'allow' | 'block') => {
    const key = `${domain}:${action}`
    setRuleBusy(key)
    setRuleNotice('')
    try {
      const res = await apiFetch<{ ok: boolean; message: string }>('/api/activity/domain-rule', {
        method: 'POST',
        body: JSON.stringify({ domain, action }),
      })
      setRuleNotice(res.message)
      setTimeout(() => setRuleNotice(''), 4000)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update AdGuard rule')
    } finally {
      setRuleBusy('')
    }
  }

  const fetchByDevice = useCallback(async () => {
    try {
      const res = await apiFetch<ActiveByDeviceResponse>(
        `/api/activity/by-device?window=${windowSec}&include_background=${includeBg}`,
      )
      setByDevice(res.devices)
      lastByDevFetchRef.current = Date.now()
    } catch {
      // surfaced in main banner
    } finally {
      setByDevLoading(false)
    }
  }, [windowSec, includeBg])

  useEffect(() => {
    fetchByDevice()
  }, [fetchByDevice])

  useEffect(() => {
    if (livePaused) return
    const id = setInterval(fetchByDevice, 10000)
    return () => clearInterval(id)
  }, [livePaused, fetchByDevice])

  const fetchActivity = useCallback(async () => {
    try {
      const qs = new URLSearchParams()
      if (deviceFilter) qs.set('device', deviceFilter)
      if (categoryFilter && categoryFilter !== 'All') qs.set('category', categoryFilter)
      if (statusFilter !== 'all') qs.set('status', statusFilter)
      if (search.trim()) qs.set('search', search.trim())
      qs.set('limit', '180')
      const res = await apiFetch<{
        items: ActivityItem[]
        categories: string[]
        summary?: ActivitySummary
        adguard: AdGuardStatus
      }>(`/api/activity?${qs.toString()}`)
      setItems(res.items)
      setCategories(res.categories)
      if (res.summary) setSummary(res.summary)
      setAdguard(res.adguard)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load activity')
    } finally {
      setLoading(false)
    }
  }, [deviceFilter, categoryFilter, statusFilter, search])

  useEffect(() => {
    const t = setTimeout(fetchActivity, 120)
    return () => clearTimeout(t)
  }, [fetchActivity])

  useEffect(() => {
    if (livePaused) return
    let ws: WebSocket | null = null
    let closed = false
    let retryTimer: ReturnType<typeof setTimeout> | null = null

    const connect = () => {
      if (closed) return
      ws = new WebSocket(buildWsUrl('/ws/activity'))
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'activity_batch' && Array.isArray(msg.items)) {
            if (Date.now() - lastByDevFetchRef.current > 2500) {
              fetchByDevice()
            }
            setItems((prev) => {
              const map = new Map<number, ActivityItem>()
              for (const row of prev) map.set(row.id, row)
              for (const incoming of msg.items as ActivityItem[]) {
                if (statusFilter !== 'all' && incoming.status !== statusFilter) continue
                if (categoryFilter !== 'All' && incoming.category !== categoryFilter) continue
                if (deviceFilter && incoming.device_name !== deviceFilter && incoming.client_ip !== deviceFilter) continue
                if (search.trim()) {
                  const q = search.trim().toLowerCase()
                  const hit =
                    incoming.domain.toLowerCase().includes(q) ||
                    incoming.service_name.toLowerCase().includes(q) ||
                    incoming.device_name.toLowerCase().includes(q) ||
                    incoming.client_ip.toLowerCase().includes(q)
                  if (!hit) continue
                }
                map.set(incoming.id, incoming)
              }
              return Array.from(map.values())
                .sort((a, b) => b.ts - a.ts || b.id - a.id)
                .slice(0, 200)
            })
          }
        } catch {
          // ignore
        }
      }
      ws.onclose = () => {
        if (!closed) retryTimer = setTimeout(connect, 3000)
      }
    }
    connect()
    return () => {
      closed = true
      if (retryTimer) clearTimeout(retryTimer)
      ws?.close()
    }
  }, [livePaused, statusFilter, categoryFilter, deviceFilter, search, fetchByDevice])

  const uniqueDevices = useMemo(() => {
    const s = new Set<string>()
    for (const r of items) s.add(r.device_name || r.client_ip)
    return Array.from(s).sort()
  }, [items])

  const totalHits = summary.total_hits || items.reduce((acc, r) => acc + r.hits, 0)
  const blockedHits = summary.blocked_hits
  const allowedHits = summary.allowed_hits
  const blockedPct = totalHits > 0 ? (blockedHits / totalHits) * 100 : 0
  const allowedPct = totalHits > 0 ? 100 - blockedPct : 0

  return (
    <div className="space-y-4">
      {adguard && adguard.state !== 'connected' && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-3 text-[13px]">
          <div className="flex items-start gap-2.5 text-[#ededed]">
            <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5a93c]" aria-hidden="true" />
            <span>
              AdGuard Home is {adguard.state.replace('_', ' ')} — {adguard.message}
            </span>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="btn-secondary shrink-0 h-8 rounded-lg px-3 text-[12px] font-medium cursor-pointer"
          >
            Open settings
          </button>
        </div>
      )}

      {/* Per-device active services summary */}
      <ActiveByDevicePanel
        devices={byDevice}
        loading={byDevLoading}
        windowSec={windowSec}
        onWindowChange={setWindowSec}
        includeBackground={includeBg}
        onToggleBackground={setIncludeBg}
        onSelectDevice={(ip) => setDeviceFilter((cur) => (cur === ip ? '' : ip))}
        onSelectService={(svc) => setSearch((cur) => (cur === svc ? '' : svc))}
      />

      {/* Allowed vs Blocked proportional bar */}
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3 text-[12px] mb-2.5">
          <div className="flex items-center gap-5 font-mono-data">
            <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
              <span className="h-2 w-2 rounded-full bg-[#4cc38a]" aria-hidden="true" />
              Allowed <span className="text-[#ededed]">{allowedHits.toLocaleString()}</span>
            </span>
            <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
              <span className="h-2 w-2 rounded-full bg-[#e5484d]" aria-hidden="true" />
              Blocked <span className="text-[#ededed]">{blockedHits.toLocaleString()}</span>
            </span>
          </div>
          <span className="font-mono-data text-[#85858b]">
            {blockedPct.toFixed(1)}% blocked of {totalHits.toLocaleString()} hits
          </span>
        </div>
        <div className="h-1.5 w-full rounded-full bg-[#232325] overflow-hidden flex">
          <div
            className="h-full bg-[#4cc38a] transition-[width] duration-300"
            style={{ width: `${allowedPct}%` }}
          />
          <div
            className="h-full bg-[#e5484d] transition-[width] duration-300"
            style={{ width: `${blockedPct}%` }}
          />
        </div>
      </div>

      {/* Toolbar */}
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-3 flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[200px]">
          <MagnifyingGlass
            size={15}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-[#85858b]"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search domain, service, or IP"
            aria-label="Search activity log"
            className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-9 pr-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter by device"
          value={deviceFilter}
          onChange={(e) => setDeviceFilter(e.target.value)}
          className="h-9 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-3 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
        >
          <option value="">All devices</option>
          {deviceFilter && !uniqueDevices.includes(deviceFilter) && (
            <option value={deviceFilter}>{deviceFilter}</option>
          )}
          {uniqueDevices.map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
        </select>

        <select
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="h-9 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-3 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
        >
          <option value="All">All categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>{c}</option>
          ))}
        </select>

        <div
          className="inline-flex h-9 items-center rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
          role="tablist"
          aria-label="Filter by DNS status"
        >
          {([
            ['all', 'All'],
            ['allowed', 'Allowed'],
            ['blocked', 'Blocked'],
          ] as const).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={statusFilter === id}
              onClick={() => setStatusFilter(id)}
              className={`h-full rounded-[6px] px-3 text-[12px] transition-colors cursor-pointer ${
                statusFilter === id
                  ? 'surface-active text-[#ededed] font-medium'
                  : 'text-[#85858b] hover:text-[#ededed]'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {ruleNotice && (
        <div className="rounded-xl border border-[#4cc38a]/30 bg-[#4cc38a]/10 px-4 py-2 text-[12px] text-[#9de3c1]">
          {ruleNotice}
        </div>
      )}

      {error && (
        <div role="alert" className="rounded-xl border border-[#e5484d]/30 bg-[#e5484d]/10 px-4 py-2.5 text-[13px] text-[#f2a2a4]">
          {error}
        </div>
      )}

      {/* Table */}
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <thead className="bg-[#141415]/60 text-[12px] text-[#85858b]">
              <tr>
                <th className="px-5 py-2.5 font-normal">Device</th>
                <th className="px-5 py-2.5 font-normal">Service / domain</th>
                <th className="px-5 py-2.5 font-normal">Status</th>
                <th className="px-5 py-2.5 font-normal text-right">Hits</th>
                <th className="px-5 py-2.5 font-normal text-right">Last seen</th>
                <th className="px-5 py-2.5 font-normal text-right">Rule</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[rgba(237,237,237,0.06)]">
              {loading ? (
                Array.from({ length: 8 }).map((_, i) => (
                  <tr key={i}>
                    <td colSpan={6} className="px-5 py-3">
                      <div className="h-5 skeleton w-full" />
                    </td>
                  </tr>
                ))
              ) : items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-5 py-12 text-center text-[#85858b]">
                    {adguard?.state === 'connected'
                      ? 'No DNS activity matches the current filters'
                      : 'Connect AdGuard Home in Events and settings to stream live activity'}
                  </td>
                </tr>
              ) : (
                items.map((row) => {
                  const hasFriendly = Boolean(row.device_name && row.device_name !== row.client_ip)
                  const blocked = row.status === 'blocked'
                  return (
                    <tr key={row.id} className="hover:bg-[#232325]/55 transition-colors">
                      <td className="px-5 py-3 whitespace-nowrap">
                        {hasFriendly ? (
                          <>
                            <div className="font-medium text-[#ededed]">{row.device_name}</div>
                            <div className="text-[12px] font-mono-data text-[#85858b]">{row.client_ip}</div>
                          </>
                        ) : (
                          <div className="font-mono-data text-[#ededed]">{row.client_ip}</div>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="inline-flex items-center rounded-[6px] border border-[rgba(237,237,237,0.1)] bg-[#232325] px-2 py-0.5 text-[12px] font-medium text-[#ededed]">
                            {row.service_name}
                          </span>
                          <span className="text-[12px] text-[#85858b]">{row.category}</span>
                        </div>
                        <div
                          className="text-[12px] font-mono-data text-[#85858b] mt-1 truncate max-w-lg"
                          title={row.domain}
                        >
                          {row.domain}
                        </div>
                      </td>
                      <td className="px-5 py-3 whitespace-nowrap" title={row.reason || undefined}>
                        <span
                          className={`inline-flex items-center gap-2 text-[12px] ${
                            blocked ? 'text-[#e5484d]' : 'text-[#4cc38a]'
                          }`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${blocked ? 'bg-[#e5484d]' : 'bg-[#4cc38a]'}`}
                            aria-hidden="true"
                          />
                          {blocked ? 'Blocked' : 'Allowed'}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-right font-mono-data text-[#ededed] whitespace-nowrap">
                        {row.hits}
                      </td>
                      <td className="px-5 py-3 text-right font-mono-data text-[#85858b] whitespace-nowrap">
                        {formatRelativeTime(row.ts)}
                      </td>
                      <td className="px-5 py-3 text-right whitespace-nowrap">
                        <button
                          type="button"
                          disabled={ruleBusy !== ''}
                          onClick={() => applyDomainRule(row.domain, blocked ? 'allow' : 'block')}
                          className={`rounded-[6px] border px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer disabled:opacity-50 ${
                            blocked
                              ? 'border-[#4cc38a]/35 bg-[#4cc38a]/10 text-[#9de3c1] hover:bg-[#4cc38a]/20'
                              : 'border-[rgba(237,237,237,0.1)] bg-[#141415] text-[#a1a1a6] hover:text-[#f2a2a4] hover:border-[#e5484d]/35'
                          }`}
                        >
                          {blocked ? 'Allow' : 'Block'}
                        </button>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
