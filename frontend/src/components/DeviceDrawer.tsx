import React, { useEffect, useState } from 'react'
import { ArrowSquareOut, Check, Globe, Lightning, Pause, Play, Pulse, X } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type {
  ActiveServiceEntry,
  ActivityItem,
  AdGuardServiceItem,
  DeviceControls,
  DeviceInfo,
  DeviceTimelineHour,
} from '../types'
import { deviceDisplayName, formatBytes, formatMs, formatRelativeTime } from '../lib/format'

const POPULAR_BLOCK_SERVICES = [
  { id: 'youtube', name: 'YouTube' },
  { id: 'tiktok', name: 'TikTok' },
  { id: 'instagram', name: 'Instagram' },
  { id: 'facebook', name: 'Facebook' },
  { id: 'netflix', name: 'Netflix' },
  { id: 'discord', name: 'Discord' },
  { id: 'roblox', name: 'Roblox' },
  { id: 'twitch', name: 'Twitch' },
  { id: 'twitter', name: 'X' },
  { id: 'reddit', name: 'Reddit' },
  { id: 'spotify', name: 'Spotify' },
  { id: 'steam', name: 'Steam' },
]

const TAG_OPTIONS = ['Servers', 'Workstations', 'Mobile', 'IoT', 'VPN Peers', 'Infrastructure', 'Unknown']
const ICON_OPTIONS = ['server', 'laptop', 'phone', 'router', 'iot', 'device']

interface DeviceDrawerProps {
  device: DeviceInfo | null
  activeServices?: ActiveServiceEntry[]
  lastDomain?: string
  onClose: () => void
  onUpdated: (d: DeviceInfo) => void
  onManageBlocking?: (deviceId: number) => void
}

interface PingResult {
  ip: string
  sent: number
  received: number
  packet_loss_pct: number
  rtts_ms: number[]
  min_ms: number | null
  avg_ms: number | null
  max_ms: number | null
  jitter_ms: number | null
  raw: string
}

interface RdnsResult {
  ip: string
  hostname: string
  forward_ips: string[]
  error: string
}

export function DeviceDrawer({
  device,
  activeServices = [],
  lastDomain = '',
  onClose,
  onUpdated,
  onManageBlocking,
}: DeviceDrawerProps) {
  const [customName, setCustomName] = useState('')
  const [tag, setTag] = useState('Unknown')
  const [icon, setIcon] = useState('device')
  const [staticLabel, setStaticLabel] = useState('')
  const [isKnown, setIsKnown] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveMsg, setSaveMsg] = useState('')

  const [recentActivity, setRecentActivity] = useState<ActivityItem[]>([])
  const [diagBusy, setDiagBusy] = useState<'ping' | 'rdns' | 'wol' | null>(null)
  const [pingRes, setPingRes] = useState<PingResult | null>(null)
  const [rdnsRes, setRdnsRes] = useState<RdnsResult | null>(null)
  const [wolMsg, setWolMsg] = useState('')
  const [diagErr, setDiagErr] = useState('')

  const [controls, setControls] = useState<DeviceControls | null>(null)
  const [catalog, setCatalog] = useState<AdGuardServiceItem[]>([])
  const [extraSvcId, setExtraSvcId] = useState('')
  const [ctrlBusy, setCtrlBusy] = useState(false)
  const [ctrlMsg, setCtrlMsg] = useState('')
  const [timeline, setTimeline] = useState<DeviceTimelineHour[]>([])
  const [activeHourIdx, setActiveHourIdx] = useState<number | null>(null)

  useEffect(() => {
    if (!device) return
    setCustomName(device.custom_name || '')
    setTag(device.tag || 'Unknown')
    setIcon(device.icon || 'device')
    setStaticLabel(device.static_ip_label || '')
    setIsKnown(Boolean(device.is_known))
    setSaveMsg('')
    setPingRes(null)
    setRdnsRes(null)
    setWolMsg('')
    setDiagErr('')
    setCtrlMsg('')
    setActiveHourIdx(null)

    apiFetch<{ device: DeviceInfo; recent_activity: ActivityItem[] }>(`/api/devices/${device.id}`)
      .then((res) => setRecentActivity(res.recent_activity || []))
      .catch(() => setRecentActivity([]))
    apiFetch<DeviceControls>(`/api/devices/${device.id}/controls`)
      .then((res) => setControls(res))
      .catch(() => setControls(null))
    apiFetch<{ hours: DeviceTimelineHour[] }>(`/api/devices/${device.id}/timeline24h`)
      .then((res) => {
        const hrs = res.hours || []
        setTimeline(hrs)
        if (hrs.length > 0) setActiveHourIdx(hrs.length - 1)
      })
      .catch(() => setTimeline([]))
    apiFetch<{ services: AdGuardServiceItem[] }>('/api/adguard/services')
      .then((res) => setCatalog(res.services || []))
      .catch(() => setCatalog([]))
  }, [device])

  useEffect(() => {
    if (!device) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [device, onClose])

  if (!device) return null

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setSaveMsg('')
    try {
      const res = await apiFetch<{ device: DeviceInfo }>(`/api/devices/${device.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          custom_name: customName,
          tag,
          icon,
          static_ip_label: staticLabel,
          is_known: isKnown,
        }),
      })
      onUpdated(res.device)
      setSaveMsg('Saved')
    } catch (err) {
      setSaveMsg(err instanceof Error ? err.message : 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  const runPing = async () => {
    setDiagBusy('ping')
    setDiagErr('')
    try {
      const res = await apiFetch<PingResult>(`/api/devices/${device.id}/ping`, { method: 'POST' })
      setPingRes(res)
    } catch (err) {
      setDiagErr(err instanceof Error ? err.message : 'Ping failed')
    } finally {
      setDiagBusy(null)
    }
  }

  const runRdns = async () => {
    setDiagBusy('rdns')
    setDiagErr('')
    try {
      const res = await apiFetch<RdnsResult>(`/api/devices/${device.id}/rdns`, { method: 'POST' })
      setRdnsRes(res)
      if (res.hostname) onUpdated({ ...device, hostname: res.hostname })
    } catch (err) {
      setDiagErr(err instanceof Error ? err.message : 'Reverse DNS lookup failed')
    } finally {
      setDiagBusy(null)
    }
  }

  const runWol = async () => {
    setDiagBusy('wol')
    setDiagErr('')
    setWolMsg('')
    try {
      const res = await apiFetch<{ ok: boolean; message: string }>(`/api/devices/${device.id}/wol`, {
        method: 'POST',
      })
      setWolMsg(res.message)
    } catch (err) {
      setDiagErr(err instanceof Error ? err.message : 'Wake-on-LAN failed')
    } finally {
      setDiagBusy(null)
    }
  }

  const toggleInternet = async () => {
    if (!controls) return
    setCtrlBusy(true)
    setCtrlMsg('')
    try {
      const nextPaused = controls.wan_allowed
      const res = await apiFetch<{ ok: boolean; wan_allowed: boolean; message: string }>(
        `/api/devices/${device.id}/internet`,
        { method: 'POST', body: JSON.stringify({ paused: nextPaused }) },
      )
      setControls((prev) => (prev ? { ...prev, wan_allowed: res.wan_allowed } : prev))
      onUpdated({ ...device, wan_allowed: res.wan_allowed })
      setCtrlMsg(res.message)
    } catch (err) {
      setCtrlMsg(err instanceof Error ? err.message : 'Internet toggle failed')
    } finally {
      setCtrlBusy(false)
    }
  }

  const updateBlockedServices = async (nextList: string[]) => {
    setCtrlBusy(true)
    setCtrlMsg('')
    try {
      const res = await apiFetch<{ ok: boolean; blocked_services: string[]; message: string }>(
        `/api/devices/${device.id}/blocked-services`,
        { method: 'POST', body: JSON.stringify({ services: nextList }) },
      )
      setControls((prev) => (prev ? { ...prev, blocked_services: res.blocked_services } : prev))
      setCtrlMsg(res.message)
    } catch (err) {
      setCtrlMsg(err instanceof Error ? err.message : 'Failed to update blocked services')
    } finally {
      setCtrlBusy(false)
    }
  }

  const toggleServiceBlock = (svcId: string) => {
    const cur = controls?.blocked_services || []
    const next = cur.includes(svcId) ? cur.filter((x) => x !== svcId) : [...cur, svcId]
    updateBlockedServices(next)
  }

  const updateDeviceSafety = async (payload: { parental_enabled?: boolean; safe_search_enabled?: boolean }, msg: string) => {
    setCtrlBusy(true)
    setCtrlMsg('')
    try {
      const res = await apiFetch<{
        ok: boolean
        policy: { parental_enabled: boolean; safe_search_enabled: boolean; blocked_services: string[] }
      }>(`/api/blocking/device/${device.id}`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      setControls((prev) =>
        prev
          ? {
              ...prev,
              parental_enabled: res.policy.parental_enabled,
              safe_search_enabled: res.policy.safe_search_enabled,
              blocked_services: res.policy.blocked_services,
            }
          : prev,
      )
      setCtrlMsg(msg)
    } catch (err) {
      setCtrlMsg(err instanceof Error ? err.message : 'Failed to update device policy')
    } finally {
      setCtrlBusy(false)
    }
  }

  const maxHourBytes = Math.max(1024, ...timeline.map((h) => h.total_bytes || 0))
  const selectedHour = activeHourIdx !== null ? timeline[activeHourIdx] : null
  const bandText =
    device.conn_type === 'wifi_5g'
      ? `5 GHz Wi-Fi${device.signal !== null && device.signal !== undefined ? ` · ${device.signal}%` : ''}`
      : device.conn_type === 'wifi_2g'
        ? `2.4 GHz Wi-Fi${device.signal !== null && device.signal !== undefined ? ` · ${device.signal}%` : ''}`
        : device.conn_type === 'ethernet'
          ? 'Ethernet'
          : '—'
  const blockedSet = new Set(controls?.blocked_services || [])
  const popularIds = new Set(POPULAR_BLOCK_SERVICES.map((p) => p.id))
  const extraBlocked = (controls?.blocked_services || []).filter((id) => !popularIds.has(id))

  const hasMac = Boolean(device.mac && device.mac.replace(/[^0-9a-fA-F]/g, '').length === 12)

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
      <div className="fixed inset-0 bg-black/70" onClick={onClose} aria-hidden="true" />
      <aside className="relative z-10 w-full max-w-md h-full bg-[#19191b] border-l border-[rgba(237,237,237,0.08)] flex flex-col">
        <div className="flex items-start justify-between gap-3 border-b border-[rgba(237,237,237,0.08)] px-5 py-4">
          <div className="min-w-0">
            <h2 id="drawer-title" className="text-[15px] font-medium text-[#ededed] truncate">
              {deviceDisplayName(device)}
            </h2>
            <p className="text-[12px] font-mono-data text-[#85858b] mt-0.5">
              {device.ip}{device.mac ? ` · ${device.mac}` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close device drawer"
            className="rounded-lg p-1.5 text-[#85858b] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-5 space-y-6">
          <section>
            <h3 className="text-[13px] font-medium text-[#a1a1a6] mb-3">Diagnostics</h3>
            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                onClick={runPing}
                disabled={diagBusy !== null}
                className="btn-secondary flex flex-col items-center gap-1.5 rounded-lg px-2 py-2.5 text-[12px] font-normal disabled:opacity-50 cursor-pointer"
              >
                <Pulse size={16} className="text-[#a1a1a6]" aria-hidden="true" />
                <span>{diagBusy === 'ping' ? 'Pinging' : 'Ping 5x'}</span>
              </button>
              <button
                type="button"
                onClick={runRdns}
                disabled={diagBusy !== null}
                className="btn-secondary flex flex-col items-center gap-1.5 rounded-lg px-2 py-2.5 text-[12px] font-normal disabled:opacity-50 cursor-pointer"
              >
                <Globe size={16} className="text-[#a1a1a6]" aria-hidden="true" />
                <span>{diagBusy === 'rdns' ? 'Lookup' : 'Reverse DNS'}</span>
              </button>
              <button
                type="button"
                onClick={runWol}
                disabled={diagBusy !== null || !hasMac}
                title={hasMac ? 'Send Wake-on-LAN magic packet' : 'MAC address required'}
                className="btn-secondary flex flex-col items-center gap-1.5 rounded-lg px-2 py-2.5 text-[12px] font-normal disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
              >
                <Lightning size={16} className="text-[#a1a1a6]" aria-hidden="true" />
                <span>{diagBusy === 'wol' ? 'Sending' : 'Wake-on-LAN'}</span>
              </button>
            </div>

            {diagErr && (
              <div className="mt-3 rounded-lg border border-[#e5484d]/30 bg-[#e5484d]/10 px-3 py-2 text-[12px] text-[#f2a2a4]">
                {diagErr}
              </div>
            )}

            {wolMsg && (
              <div className="mt-3 rounded-lg border border-[#4cc38a]/30 bg-[#4cc38a]/10 px-3 py-2 text-[12px] text-[#9de3c1]">
                {wolMsg}
              </div>
            )}

            {pingRes && (
              <div className="mt-3 rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-3 text-[12px] font-mono-data space-y-1.5">
                <div className="flex justify-between text-[#a1a1a6]">
                  <span>Received {pingRes.received}/{pingRes.sent}</span>
                  <span>Loss {pingRes.packet_loss_pct}%</span>
                </div>
                <div className="grid grid-cols-3 gap-2 text-[#85858b]">
                  <div>Avg <span className="text-[#ededed]">{formatMs(pingRes.avg_ms)}</span></div>
                  <div>Min/max <span className="text-[#ededed]">{pingRes.min_ms ?? '—'}/{pingRes.max_ms ?? '—'}</span></div>
                  <div>Jitter <span className="text-[#ededed]">{formatMs(pingRes.jitter_ms)}</span></div>
                </div>
              </div>
            )}

            {rdnsRes && (
              <div className="mt-3 rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-3 text-[12px] font-mono-data space-y-1">
                <div className="text-[#a1a1a6]">
                  PTR <span className="text-[#ededed]">{rdnsRes.hostname || 'None'}</span>
                </div>
                {rdnsRes.forward_ips.length > 0 && (
                  <div className="text-[#85858b]">Forward {rdnsRes.forward_ips.join(', ')}</div>
                )}
                {rdnsRes.error && <div className="text-[#e5a93c]">{rdnsRes.error}</div>}
              </div>
            )}
          </section>

          <section className="border-t border-[rgba(237,237,237,0.08)] pt-5 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-[13px] font-medium text-[#a1a1a6]">Access controls</h3>
              {controls && (
                <button
                  type="button"
                  onClick={toggleInternet}
                  disabled={ctrlBusy || !controls.can_pause}
                  title={
                    controls.protected
                      ? 'Gateway and server cannot be paused'
                      : controls.pause_supported === false
                        ? 'Internet pause is not supported by the current router provider'
                        : undefined
                  }
                  className={`inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${
                    controls.wan_allowed
                      ? 'btn-secondary text-[#ededed]'
                      : 'bg-[#e5484d]/20 border border-[#e5484d]/40 text-[#f2a2a4]'
                  }`}
                >
                  {controls.wan_allowed ? (
                    <>
                      <Pause size={12} weight="fill" aria-hidden="true" />
                      <span>Pause internet</span>
                    </>
                  ) : (
                    <>
                      <Play size={12} weight="fill" aria-hidden="true" />
                      <span>Resume internet</span>
                    </>
                  )}
                </button>
              )}
            </div>

            {controls?.protected ? (
              <div className="rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] px-3 py-2.5 text-[12px] text-[#85858b] leading-relaxed">
                Protected infrastructure device — exempt from internet pause and DNS content blocking so homelab services stay unaffected.
              </div>
            ) : controls?.adguard_connected && (
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    disabled={ctrlBusy}
                    onClick={() =>
                      updateDeviceSafety(
                        { parental_enabled: !controls.parental_enabled },
                        controls.parental_enabled ? 'Adult filter disabled' : 'Adult sites blocked',
                      )
                    }
                    className={`rounded-[8px] border px-2.5 py-2 text-left text-[12px] transition-colors cursor-pointer disabled:opacity-50 ${
                      controls.parental_enabled
                        ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4]'
                        : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6] hover:text-[#ededed]'
                    }`}
                  >
                    <div className="font-medium text-[#ededed]">Adult websites</div>
                    <div className="text-[11px]">{controls.parental_enabled ? 'Blocked' : 'Allowed'}</div>
                  </button>
                  <button
                    type="button"
                    disabled={ctrlBusy}
                    onClick={() =>
                      updateDeviceSafety(
                        { safe_search_enabled: !controls.safe_search_enabled },
                        controls.safe_search_enabled ? 'Safe Search disabled' : 'Safe Search enabled',
                      )
                    }
                    className={`rounded-[8px] border px-2.5 py-2 text-left text-[12px] transition-colors cursor-pointer disabled:opacity-50 ${
                      controls.safe_search_enabled
                        ? 'border-[#4cc38a]/40 bg-[#4cc38a]/15 text-[#9de3c1]'
                        : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6] hover:text-[#ededed]'
                    }`}
                  >
                    <div className="font-medium text-[#ededed]">Safe Search</div>
                    <div className="text-[11px]">{controls.safe_search_enabled ? 'On' : 'Off'}</div>
                  </button>
                  <button
                    type="button"
                    disabled={ctrlBusy}
                    onClick={() => toggleServiceBlock('icloud_private_relay')}
                    className={`col-span-2 rounded-[8px] border px-2.5 py-2 text-left text-[12px] transition-colors cursor-pointer disabled:opacity-50 flex items-center justify-between gap-2 ${
                      blockedSet.has('icloud_private_relay')
                        ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4]'
                        : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6] hover:text-[#ededed]'
                    }`}
                  >
                    <span className="font-medium text-[#ededed]">iCloud Private Relay</span>
                    <span className="text-[11px]">{blockedSet.has('icloud_private_relay') ? 'Blocked' : 'Allowed'}</span>
                  </button>
                </div>

                {onManageBlocking && (
                  <button
                    type="button"
                    onClick={() => {
                      onManageBlocking(device.id)
                      onClose()
                    }}
                    className="text-[12px] text-[#52a8ff] hover:underline cursor-pointer"
                  >
                    Manage all blocking rules and custom websites →
                  </button>
                )}

                <div className="text-[12px] text-[#85858b]">Block services (AdGuard Home)</div>
                <div className="flex flex-wrap gap-1.5">
                  {POPULAR_BLOCK_SERVICES.map((svc) => {
                    const isBlocked = blockedSet.has(svc.id)
                    return (
                      <button
                        key={svc.id}
                        type="button"
                        disabled={ctrlBusy}
                        onClick={() => toggleServiceBlock(svc.id)}
                        className={`rounded-[6px] border px-2 py-1 text-[12px] transition-colors cursor-pointer disabled:opacity-50 ${
                          isBlocked
                            ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4]'
                            : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6] hover:text-[#ededed]'
                        }`}
                      >
                        {isBlocked ? `Blocked · ${svc.name}` : svc.name}
                      </button>
                    )
                  })}
                  {extraBlocked.map((id) => (
                    <button
                      key={id}
                      type="button"
                      disabled={ctrlBusy}
                      onClick={() => toggleServiceBlock(id)}
                      className="rounded-[6px] border border-[#e5484d]/40 bg-[#e5484d]/15 px-2 py-1 text-[12px] text-[#f2a2a4] cursor-pointer"
                    >
                      Blocked · {id}
                    </button>
                  ))}
                </div>
                {catalog.length > 0 && (
                  <div className="flex items-center gap-2 pt-1">
                    <select
                      aria-label="Add another service to block"
                      value={extraSvcId}
                      onChange={(e) => setExtraSvcId(e.target.value)}
                      className="flex-1 h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed]"
                    >
                      <option value="">More services…</option>
                      {catalog
                        .filter((c) => !blockedSet.has(c.id))
                        .map((c) => (
                          <option key={c.id} value={c.id}>{c.name}</option>
                        ))}
                    </select>
                    <button
                      type="button"
                      disabled={!extraSvcId || ctrlBusy}
                      onClick={() => {
                        if (!extraSvcId) return
                        toggleServiceBlock(extraSvcId)
                        setExtraSvcId('')
                      }}
                      className="btn-secondary h-8 rounded-lg px-3 text-[12px] cursor-pointer disabled:opacity-40"
                    >
                      Block
                    </button>
                  </div>
                )}
              </div>
            )}
            {ctrlMsg && <div className="text-[12px] text-[#4cc38a]">{ctrlMsg}</div>}
          </section>

          <section className="border-t border-[rgba(237,237,237,0.08)] pt-5 space-y-2.5">
            <h3 className="text-[13px] font-medium text-[#a1a1a6]">24-hour activity strip</h3>
            {timeline.length === 0 ? (
              <p className="text-[12px] text-[#85858b]">No hourly data recorded yet</p>
            ) : (
              <div className="rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-3 space-y-2.5">
                <div className="h-14 flex items-end gap-[3px]">
                  {timeline.map((h, i) => {
                    const pct = h.total_bytes > 0 ? Math.max(8, (h.total_bytes / maxHourBytes) * 100) : 4
                    const sel = i === activeHourIdx
                    return (
                      <button
                        key={h.hour_ts}
                        type="button"
                        onClick={() => setActiveHourIdx(i)}
                        onMouseEnter={() => setActiveHourIdx(i)}
                        title={`${new Date(h.hour_ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} · ${formatBytes(h.total_bytes)}`}
                        className={`flex-1 rounded-t-[2px] transition-colors cursor-pointer ${
                          sel
                            ? 'bg-[#52a8ff]'
                            : h.total_bytes > 0
                              ? 'bg-[#4cc38a]/70 hover:bg-[#4cc38a]'
                              : 'bg-[#232325]'
                        }`}
                        style={{ height: `${pct}%` }}
                      />
                    )
                  })}
                </div>
                {selectedHour && (
                  <div className="text-[12px] space-y-1 tabular-nums">
                    <div className="flex items-center justify-between text-[#a1a1a6]">
                      <span>
                        {new Date(selectedHour.hour_ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                      </span>
                      <span>
                        <span className="text-[#4cc38a]">↓ {formatBytes(selectedHour.down_bytes)}</span>
                        <span className="text-[#525257] mx-1.5">·</span>
                        <span className="text-[#52a8ff]">↑ {formatBytes(selectedHour.up_bytes)}</span>
                      </span>
                    </div>
                    {selectedHour.top_services.length > 0 && (
                      <div className="text-[#85858b] truncate">
                        {selectedHour.top_services.map((s) => `${s.service_name} (${s.hits})`).join(', ')}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </section>

          <form onSubmit={handleSave} className="space-y-3 border-t border-[rgba(237,237,237,0.08)] pt-5">
            <h3 className="text-[13px] font-medium text-[#a1a1a6]">Inventory details</h3>

            <div>
              <label htmlFor="dev-name" className="block text-[12px] text-[#85858b] mb-1">Custom name</label>
              <input
                id="dev-name"
                type="text"
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder={device.hostname || device.vendor || device.ip}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="dev-tag" className="block text-[12px] text-[#85858b] mb-1">Group</label>
                <select
                  id="dev-tag"
                  value={tag}
                  onChange={(e) => setTag(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
                >
                  {TAG_OPTIONS.map((t) => (
                    <option key={t} value={t}>{t}</option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="dev-icon" className="block text-[12px] text-[#85858b] mb-1">Icon</label>
                <select
                  id="dev-icon"
                  value={icon}
                  onChange={(e) => setIcon(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
                >
                  {ICON_OPTIONS.map((ic) => (
                    <option key={ic} value={ic}>{ic}</option>
                  ))}
                </select>
              </div>
            </div>

            <div>
              <label htmlFor="dev-static" className="block text-[12px] text-[#85858b] mb-1">Static IP label</label>
              <input
                id="dev-static"
                type="text"
                value={staticLabel}
                onChange={(e) => setStaticLabel(e.target.value)}
                placeholder="DHCP reservation"
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>

            <label className="flex items-center gap-2 text-[12px] text-[#a1a1a6] cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={isKnown}
                onChange={(e) => setIsKnown(e.target.checked)}
                className="rounded border-[rgba(237,237,237,0.2)] bg-[#141415]"
              />
              Mark as known device
            </label>

            <div className="flex items-center gap-3 pt-1">
              <button
                type="submit"
                disabled={saving}
                className="btn-primary inline-flex h-8 items-center gap-1.5 rounded-lg px-3.5 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
              >
                <Check size={14} weight="bold" aria-hidden="true" />
                {saving ? 'Saving' : 'Save changes'}
              </button>
              {saveMsg && <span className="text-[12px] text-[#4cc38a]">{saveMsg}</span>}
            </div>
          </form>

          <section className="border-t border-[rgba(237,237,237,0.08)] pt-5 text-[12px] space-y-2">
            <h3 className="text-[13px] font-medium text-[#a1a1a6] mb-2">Metadata</h3>
            <div className="flex justify-between">
              <span className="text-[#85858b]">Connection</span>
              <span className={`tabular-nums ${device.signal !== null && device.signal !== undefined && device.signal < 45 ? 'text-[#e5a93c]' : 'text-[#ededed]'}`}>
                {bandText}
              </span>
            </div>
            {device.dns_bypass && (
              <div className="rounded-lg border border-[#e5a93c]/30 bg-[#e5a93c]/10 px-3 py-2 text-[12px] text-[#e5a93c]">
                Possible DNS bypass: {device.dns_bypass_reason || 'active traffic with zero AdGuard queries'}
              </div>
            )}
            <div className="flex justify-between">
              <span className="text-[#85858b]">Vendor</span>
              <span className="text-[#ededed]">{device.vendor || 'Unknown'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-[#85858b]">Hostname</span>
              <span className="font-mono-data text-[#ededed]">{device.hostname || '—'}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-[#85858b]">First seen</span>
              <span className="font-mono-data text-[#ededed]">{formatRelativeTime(device.first_seen)}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-[#85858b]">Last seen</span>
              <span className="font-mono-data text-[#ededed]">{formatRelativeTime(device.last_seen)}</span>
            </div>
          </section>

          <section className="border-t border-[rgba(237,237,237,0.08)] pt-5 space-y-2.5">
            <h3 className="text-[13px] font-medium text-[#a1a1a6]">Active right now</h3>
            {lastDomain && (
              <div className="flex items-center justify-between gap-2 text-[12px]">
                <span className="text-[#85858b]">Last accessed</span>
                <a
                  href={`https://${lastDomain}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 font-medium text-[#ededed] hover:text-[#52a8ff] truncate max-w-[240px]"
                >
                  <span className="truncate">{lastDomain}</span>
                  <ArrowSquareOut size={12} className="shrink-0 text-[#85858b]" aria-hidden="true" />
                </a>
              </div>
            )}
            {activeServices.length === 0 ? (
              <p className="text-[12px] text-[#85858b]">No active app traffic detected</p>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {activeServices.map((s) => (
                  <span
                    key={`${s.service_name}-${s.category}`}
                    title={s.top_domain || s.service_name}
                    className={`inline-flex items-center gap-1.5 rounded-[6px] border px-2 py-1 text-[12px] ${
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
                    <span>{s.service_name}</span>
                    <span className="text-[#85858b]">{s.hits}</span>
                  </span>
                ))}
              </div>
            )}
          </section>

          <section className="border-t border-[rgba(237,237,237,0.08)] pt-5">
            <h3 className="text-[13px] font-medium text-[#a1a1a6] mb-2.5">Recent DNS activity</h3>
            {recentActivity.length === 0 ? (
              <p className="text-[12px] text-[#85858b]">No recent queries logged for this IP</p>
            ) : (
              <div className="divide-y divide-[rgba(237,237,237,0.06)] rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415]">
                {recentActivity.slice(0, 12).map((a) => (
                  <div key={a.id} className="flex items-center justify-between gap-3 px-3 py-2 text-[12px]">
                    <div className="min-w-0">
                      <div className="font-medium text-[#ededed] truncate">{a.service_name}</div>
                      <div className="font-mono-data text-[#85858b] truncate">{a.domain}</div>
                    </div>
                    <span
                      className={`shrink-0 inline-flex items-center gap-1.5 text-[12px] ${
                        a.status === 'blocked' ? 'text-[#e5484d]' : 'text-[#4cc38a]'
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          a.status === 'blocked' ? 'bg-[#e5484d]' : 'bg-[#4cc38a]'
                        }`}
                        aria-hidden="true"
                      />
                      {a.status === 'blocked' ? 'Blocked' : 'Allowed'}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </aside>
    </div>
  )
}
