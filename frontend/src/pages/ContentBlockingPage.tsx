import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ArrowSquareOut,
  CaretDown,
  CaretUp,
  Check,
  Copy,
  MagnifyingGlass,
  Plus,
  ShieldSlash,
  Trash,
  WarningCircle,
} from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type {
  BlockingOverviewResponse,
  BlockPageConfig,
  DeviceBlockingPolicy,
  DeviceInfo,
  HomelabExemptionStatus,
  TabId,
} from '../types'
import { deviceDisplayName, formatRelativeTime } from '../lib/format'

const ACCENT_OPTIONS: Array<{ id: BlockPageConfig['accent']; label: string; hex: string; bg: string; border: string }> = [
  { id: 'red', label: 'Red', hex: '#e5484d', bg: 'rgba(229,72,77,0.14)', border: 'rgba(229,72,77,0.35)' },
  { id: 'amber', label: 'Amber', hex: '#e5a93c', bg: 'rgba(229,169,60,0.14)', border: 'rgba(229,169,60,0.35)' },
  { id: 'blue', label: 'Blue', hex: '#52a8ff', bg: 'rgba(82,168,255,0.14)', border: 'rgba(82,168,255,0.35)' },
  { id: 'neutral', label: 'Neutral', hex: '#ededed', bg: 'rgba(237,237,237,0.08)', border: 'rgba(237,237,237,0.22)' },
]

interface ContentBlockingPageProps {
  initialDeviceId?: number | null
  onClearInitialDevice?: () => void
  onNavigate: (tab: TabId) => void
}

export function ContentBlockingPage({
  initialDeviceId = null,
  onClearInitialDevice,
  onNavigate,
}: ContentBlockingPageProps) {
  const [scope, setScope] = useState<'global' | 'device'>('global')
  const [devices, setDevices] = useState<DeviceInfo[]>([])
  const [selectedDeviceId, setSelectedDeviceId] = useState<number | null>(null)
  const [data, setData] = useState<BlockingOverviewResponse | null>(null)
  const [devPolicy, setDevPolicy] = useState<DeviceBlockingPolicy | null>(null)
  const [devProtected, setDevProtected] = useState(false)
  const [showExemptEditor, setShowExemptEditor] = useState(false)
  const [exemptInput, setExemptInput] = useState('')

  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')

  const [expandedCats, setExpandedCats] = useState<Record<string, boolean>>({})
  const [svcSearch, setSvcSearch] = useState('')

  const [newDomain, setNewDomain] = useState('')
  const [newReason, setNewReason] = useState('')
  const [siteFilter, setSiteFilter] = useState<'all' | 'global' | 'device'>('all')

  const [bpMode, setBpMode] = useState<'default' | 'custom_ip'>('default')
  const [bpIp, setBpIp] = useState('192.168.31.10')
  const [bpIpv6, setBpIpv6] = useState('')
  const [bpTitle, setBpTitle] = useState('Access to this website is blocked')
  const [bpMessage, setBpMessage] = useState('This domain is restricted by your network content policy.')
  const [bpFooter, setBpFooter] = useState('Contact your network administrator if you believe this is a mistake.')
  const [bpAccent, setBpAccent] = useState<BlockPageConfig['accent']>('red')
  const [bpShowDomain, setBpShowDomain] = useState(true)
  const [copiedUrl, setCopiedUrl] = useState(false)

  const flashNotice = (msg: string) => {
    setNotice(msg)
    setTimeout(() => setNotice(''), 3500)
  }

  const loadOverview = useCallback(async () => {
    try {
      const [ov, devRes] = await Promise.all([
        apiFetch<BlockingOverviewResponse>('/api/blocking/overview'),
        apiFetch<{ devices: DeviceInfo[] }>('/api/devices'),
      ])
      setData(ov)
      setDevices(devRes.devices || [])
      setBpMode(ov.global.blocking_mode === 'custom_ip' ? 'custom_ip' : 'default')
      setBpIp(ov.block_page.ip || ov.global.blocking_ipv4 || '192.168.31.10')
      setBpIpv6(ov.block_page.ipv6 || ov.global.blocking_ipv6 || '')
      setBpTitle(ov.block_page.title)
      setBpMessage(ov.block_page.message)
      setBpFooter(ov.block_page.footer)
      setBpAccent(ov.block_page.accent)
      setBpShowDomain(ov.block_page.show_domain)
      setExemptInput(ov.homelab_exemption?.custom_ips || '')
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load content blocking')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadOverview()
  }, [loadOverview])

  useEffect(() => {
    if (initialDeviceId) {
      setScope('device')
      setSelectedDeviceId(initialDeviceId)
      onClearInitialDevice?.()
    } else if (selectedDeviceId === null && devices.length > 0) {
      setSelectedDeviceId(devices[0].id)
    }
  }, [initialDeviceId, devices, selectedDeviceId, onClearInitialDevice])

  const loadDevicePolicy = useCallback(async (devId: number) => {
    try {
      const res = await apiFetch<{ policy: DeviceBlockingPolicy; protected?: boolean }>(`/api/blocking/device/${devId}`)
      setDevPolicy(res.policy)
      setDevProtected(Boolean(res.protected))
    } catch {
      setDevPolicy(null)
      setDevProtected(false)
    }
  }, [])

  useEffect(() => {
    if (scope === 'device' && selectedDeviceId !== null) {
      loadDevicePolicy(selectedDeviceId)
    }
  }, [scope, selectedDeviceId, loadDevicePolicy])

  const selectedDevice = useMemo(
    () => devices.find((d) => d.id === selectedDeviceId) || null,
    [devices, selectedDeviceId],
  )

  const activeBlockedServices = useMemo(() => {
    if (scope === 'global') return data?.global.blocked_services || []
    return devPolicy?.blocked_services || []
  }, [scope, data?.global.blocked_services, devPolicy?.blocked_services])

  const activeBlockedSet = useMemo(() => new Set(activeBlockedServices), [activeBlockedServices])

  const serviceNameMap = useMemo(() => {
    const m = new Map<string, string>()
    for (const s of data?.all_services || []) m.set(s.id, s.name)
    return m
  }, [data?.all_services])

  const updateGlobal = async (payload: Partial<{
    parental_enabled: boolean
    nsfw_list_enabled: boolean
    safe_search_enabled: boolean
    blocked_services: string[]
  }>, msg: string) => {
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch<{
        ok: boolean
        global: BlockingOverviewResponse['global']
        homelab_exemption?: HomelabExemptionStatus
      }>('/api/blocking/global', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      setData((prev) =>
        prev
          ? {
              ...prev,
              global: res.global,
              homelab_exemption: res.homelab_exemption || prev.homelab_exemption,
            }
          : prev,
      )
      flashNotice(msg)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update network policy')
    } finally {
      setBusy(false)
    }
  }

  const handleEnforceHomelab = async (customIps?: string) => {
    setBusy(true)
    setError('')
    try {
      const body = customIps !== undefined ? { custom_ips: customIps } : {}
      const res = await apiFetch<{ ok: boolean; homelab_exemption: HomelabExemptionStatus }>(
        '/api/blocking/homelab-exemption/enforce',
        { method: 'POST', body: JSON.stringify(body) },
      )
      setData((prev) => (prev ? { ...prev, homelab_exemption: res.homelab_exemption } : prev))
      setExemptInput(res.homelab_exemption.custom_ips || '')
      if (customIps !== undefined) setShowExemptEditor(false)
      flashNotice('Homelab and Docker DNS exemption verified')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to protect homelab services')
    } finally {
      setBusy(false)
    }
  }

  const updateDevice = async (payload: Partial<{
    parental_enabled: boolean
    safe_search_enabled: boolean
    blocked_services: string[]
  }>, msg: string) => {
    if (selectedDeviceId === null) return
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch<{ ok: boolean; policy: DeviceBlockingPolicy }>(
        `/api/blocking/device/${selectedDeviceId}`,
        { method: 'PUT', body: JSON.stringify(payload) },
      )
      setDevPolicy(res.policy)
      flashNotice(msg)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update device policy')
    } finally {
      setBusy(false)
    }
  }

  const applyServicesList = (nextIds: string[], msg: string) => {
    const unique = Array.from(new Set(nextIds)).sort()
    if (scope === 'global') {
      updateGlobal({ blocked_services: unique }, msg)
    } else {
      updateDevice({ blocked_services: unique }, msg)
    }
  }

  const toggleSingleService = (svcId: string) => {
    const label = serviceNameMap.get(svcId) || svcId
    if (activeBlockedSet.has(svcId)) {
      applyServicesList(activeBlockedServices.filter((x) => x !== svcId), `Unblocked ${label}`)
    } else {
      applyServicesList([...activeBlockedServices, svcId], `Blocked ${label}`)
    }
  }

  const toggleCategory = (catName: string, svcIds: string[]) => {
    const allBlocked = svcIds.every((id) => activeBlockedSet.has(id))
    if (allBlocked) {
      const removeSet = new Set(svcIds)
      applyServicesList(
        activeBlockedServices.filter((id) => !removeSet.has(id)),
        `Unblocked ${catName}`,
      )
    } else {
      applyServicesList([...activeBlockedServices, ...svcIds], `Blocked ${catName}`)
    }
  }

  const handleAddWebsite = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newDomain.trim()) return
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch<{ ok: boolean; website: BlockingOverviewResponse['blocked_websites'][number] }>(
        '/api/blocking/websites',
        {
          method: 'POST',
          body: JSON.stringify({
            domain: newDomain.trim(),
            scope,
            device_id: scope === 'device' ? selectedDeviceId : null,
            reason: newReason.trim(),
          }),
        },
      )
      setData((prev) => {
        if (!prev) return prev
        const without = prev.blocked_websites.filter((w) => w.id !== res.website.id)
        return { ...prev, blocked_websites: [res.website, ...without] }
      })
      setNewDomain('')
      setNewReason('')
      flashNotice(`Blocked ${res.website.domain}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to block website')
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteWebsite = async (id: number, domain: string) => {
    setBusy(true)
    setError('')
    try {
      await apiFetch(`/api/blocking/websites/${id}`, { method: 'DELETE' })
      setData((prev) =>
        prev ? { ...prev, blocked_websites: prev.blocked_websites.filter((w) => w.id !== id) } : prev,
      )
      flashNotice(`Unblocked ${domain}`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to unblock website')
    } finally {
      setBusy(false)
    }
  }

  const handleSaveBlockPage = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch<{ ok: boolean; block_page: BlockPageConfig; global: BlockingOverviewResponse['global'] }>(
        '/api/blocking/page',
        {
          method: 'PUT',
          body: JSON.stringify({
            title: bpTitle,
            message: bpMessage,
            footer: bpFooter,
            accent: bpAccent,
            show_domain: bpShowDomain,
            ip: bpIp,
            ipv6: bpIpv6,
            mode: bpMode,
          }),
        },
      )
      setData((prev) => (prev ? { ...prev, block_page: res.block_page, global: res.global } : prev))
      flashNotice('Block page and AdGuard redirect mode saved')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save block page')
    } finally {
      setBusy(false)
    }
  }

  const filteredWebsites = useMemo(() => {
    const list = data?.blocked_websites || []
    return list.filter((w) => {
      if (siteFilter === 'global') return w.scope === 'global'
      if (siteFilter === 'device') {
        if (w.scope !== 'device') return false
        return selectedDevice ? w.device_ip === selectedDevice.ip : true
      }
      return true
    })
  }, [data?.blocked_websites, siteFilter, selectedDevice])

  const filteredCatalog = useMemo(() => {
    const q = svcSearch.trim().toLowerCase()
    if (!q) return []
    return (data?.all_services || [])
      .filter((s) => s.name.toLowerCase().includes(q) || s.id.toLowerCase().includes(q))
      .slice(0, 24)
  }, [data?.all_services, svcSearch])

  const adultEnabled = scope === 'global' ? Boolean(data?.global.parental_enabled) : Boolean(devPolicy?.parental_enabled)
  const adultInherited = scope === 'device' && Boolean(devPolicy?.use_global_settings) && Boolean(data?.global.parental_enabled)
  const safeSearchEnabled = scope === 'global' ? Boolean(data?.global.safe_search_enabled) : Boolean(devPolicy?.safe_search_enabled)
  const safeSearchInherited = scope === 'device' && Boolean(devPolicy?.use_global_settings) && Boolean(data?.global.safe_search_enabled)
  const controlsDisabled = busy || (scope === 'device' && devProtected)
  const homelab = data?.homelab_exemption
  const bypassDevices = useMemo(
    () => devices.filter((d) => Boolean(d.is_online) && Boolean(d.dns_bypass)),
    [devices],
  )
  const privateRelayBlocked = (data?.global.blocked_services || []).includes('icloud_private_relay')
  const scopePrivateRelayBlocked = activeBlockedSet.has('icloud_private_relay')
  const accentMeta = ACCENT_OPTIONS.find((a) => a.id === bpAccent) || ACCENT_OPTIONS[0]
  const blockPageUrl = `${window.location.protocol}//${window.location.host}/blocked`

  const copyRedirectUrl = () => {
    navigator.clipboard?.writeText(blockPageUrl).catch(() => {})
    setCopiedUrl(true)
    setTimeout(() => setCopiedUrl(false), 1800)
  }

  return (
    <div className="space-y-6">
      {data && !data.global.adguard_connected && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-3 text-[13px]">
          <div className="flex items-start gap-2.5 text-[#ededed]">
            <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5a93c]" aria-hidden="true" />
            <span>AdGuard Home is not connected. Configure credentials in Events and settings to enforce blocking.</span>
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

      {/* Network-Wide IPv6 DNS Bypass Diagnostics Banner */}
      {data?.global.adguard_connected && data.diagnostics && (!data.diagnostics.adguard_protection_enabled || !data.diagnostics.adguard_filtering_enabled) && (
        <div className="rounded-[14px] border border-[#e5484d]/40 bg-[#e5484d]/10 px-4 py-3.5 text-[13px] flex items-start gap-2.5">
          <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5484d]" aria-hidden="true" />
          <div className="space-y-1">
            <div className="font-medium text-[#ededed]">AdGuard Home DNS protection or filtering is paused</div>
            <p className="text-[12px] text-[#a1a1a6] leading-relaxed">
              Enable protection and DNS filtering in AdGuard Home so blocking rules take effect.
            </p>
          </div>
        </div>
      )}

      {data?.global.adguard_connected && data.diagnostics?.ipv6_dns_bypass && (
        <div className="rounded-[14px] border border-[#e5484d]/40 bg-[#e5484d]/10 px-4 py-3.5 text-[13px] flex items-start gap-2.5">
          <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5484d]" aria-hidden="true" />
          <div className="space-y-1.5">
            <div className="font-medium text-[#ededed]">
              Router IPv6 DNS is bypassing AdGuard Home across your network
            </div>
            <p className="text-[12px] text-[#a1a1a6] leading-relaxed">
              Your router is advertising{' '}
              <span className="text-[#ededed] tabular-nums">{data.diagnostics.ipv6_nameservers.join(', ')}</span>{' '}
              as the primary DNS server ahead of AdGuard Home{' '}
              <span className="text-[#ededed] tabular-nums">({data.diagnostics.host_lan_ip})</span>, so LAN devices send queries to the router upstream ISP DNS instead of AdGuard Home.
            </p>
            <p className="text-[12px] text-[#ededed]/85 leading-relaxed">
              {data.diagnostics.adguard_bridge_mode
                ? `To keep IPv6 enabled on your router while fixing blocking on every device: switch AdGuard Home to host networking on web port 8080 with a static ULA IPv6 address on ${data.diagnostics.host_lan_ip} (so Docker does not rewrite IPv6 clients to 172.21.0.1), then set the router custom IPv6 DNS server at ${data.diagnostics.router_url} to that single IPv6 address.`
                : `To keep IPv6 enabled on your router while fixing blocking on every device: set the router custom IPv6 DNS server at ${data.diagnostics.router_url} to your server IPv6 address so queries go directly to AdGuard Home.`}
            </p>
          </div>
        </div>
      )}

      {/* Homelab & Docker Exemption Card */}
      {data?.global.adguard_connected && homelab && (
        <div
          className={`rounded-[14px] border px-4 py-3.5 text-[13px] ${
            homelab.protected
              ? 'border-[rgba(237,237,237,0.08)] bg-[#19191b]'
              : 'border-[#e5a93c]/35 bg-[#e5a93c]/8'
          }`}
        >
          <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
            <div className="space-y-1 min-w-0">
              <div className="flex items-center gap-2 font-medium text-[#ededed]">
                <span
                  className="h-2 w-2 rounded-full shrink-0"
                  style={{ background: homelab.protected ? '#4cc38a' : '#e5a93c' }}
                  aria-hidden="true"
                />
                <span>
                  {homelab.protected
                    ? 'Homelab and Docker services are exempt from blocking'
                    : 'Homelab DNS exemption needs attention'}
                </span>
              </div>
              {homelab.protected ? (
                <p className="text-[12px] text-[#85858b] leading-relaxed">
                  WordPress, Facebook and Google Analytics server integrations, and all containers on{' '}
                  <span className="text-[#a1a1a6] tabular-nums">{homelab.current_ids.join(', ')}</span>{' '}
                  bypass AdGuard restrictions. External website visitors are unaffected.
                </p>
              ) : (
                <ul className="text-[12px] text-[#ededed]/85 space-y-0.5 pl-4 list-disc">
                  {homelab.issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
              )}
            </div>
            <div className="flex items-center gap-2 shrink-0">
              {!homelab.protected && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleEnforceHomelab()}
                  className="btn-primary h-8 rounded-lg px-3 text-[12px] font-medium cursor-pointer disabled:opacity-50"
                >
                  Protect homelab now
                </button>
              )}
              <button
                type="button"
                onClick={() => setShowExemptEditor((v) => !v)}
                className="btn-secondary h-8 rounded-lg px-3 text-[12px] font-medium cursor-pointer"
              >
                {showExemptEditor ? 'Close' : 'Edit exempt IPs'}
              </button>
            </div>
          </div>

          {showExemptEditor && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                handleEnforceHomelab(exemptInput)
              }}
              className="mt-3 pt-3 border-t border-[rgba(237,237,237,0.08)] flex flex-wrap items-center gap-2.5"
            >
              <input
                value={exemptInput}
                onChange={(e) => setExemptInput(e.target.value)}
                placeholder="Optional extra IPs or CIDRs, e.g. 192.168.31.20, 10.0.0.0/24"
                aria-label="Extra exempt IPs or CIDRs"
                className="flex-1 min-w-[240px] h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
              <button
                type="submit"
                disabled={busy}
                className="btn-primary h-9 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer disabled:opacity-50"
              >
                Save and enforce
              </button>
            </form>
          )}
        </div>
      )}

      {/* DNS Bypass Warning Banner */}
      {data?.global.adguard_connected && bypassDevices.length > 0 && (
        <div className="rounded-[14px] border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-3.5 text-[13px] flex flex-col sm:flex-row sm:items-start justify-between gap-3">
          <div className="flex items-start gap-2.5 min-w-0">
            <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5a93c]" aria-hidden="true" />
            <div className="space-y-1">
              <div className="font-medium text-[#ededed]">
                {bypassDevices.length === 1
                  ? `${deviceDisplayName(bypassDevices[0])} (${bypassDevices[0].ip}) is bypassing AdGuard DNS`
                  : `${bypassDevices.length} devices are bypassing AdGuard DNS`}
              </div>
              <p className="text-[12px] text-[#a1a1a6] leading-relaxed">
                {bypassDevices.length > 1 && (
                  <span className="text-[#ededed]">
                    {bypassDevices.map((d) => `${deviceDisplayName(d)} (${d.ip})`).join(', ')}.{' '}
                  </span>
                )}
                Content blocking will not apply until their DNS queries reach AdGuard Home. On iPhone or iPad, turn off
                <span className="text-[#ededed]"> Limit IP Address Tracking</span> in Wi-Fi settings, set Manual DNS to{' '}
                <span className="text-[#ededed] tabular-nums">{data.block_page.ip || '192.168.31.10'}</span> (or point the router custom IPv6 DNS to AdGuard Home),
                and ensure no VPN or Secure DNS profile is active.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              const cur = data.global.blocked_services || []
              const next = privateRelayBlocked
                ? cur.filter((id) => id !== 'icloud_private_relay')
                : [...cur, 'icloud_private_relay']
              updateGlobal(
                { blocked_services: next },
                privateRelayBlocked
                  ? 'Allowed iCloud Private Relay across the network'
                  : 'Blocked iCloud Private Relay across the network',
              )
            }}
            className="btn-secondary shrink-0 h-8 rounded-lg px-3 text-[12px] font-medium cursor-pointer disabled:opacity-50"
          >
            {privateRelayBlocked ? 'Allow iCloud Private Relay' : 'Block iCloud Private Relay'}
          </button>
        </div>
      )}

      {/* Scope Bar */}
      <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div
            className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
            role="tablist"
            aria-label="Blocking policy scope"
          >
            <button
              type="button"
              role="tab"
              aria-selected={scope === 'global'}
              onClick={() => setScope('global')}
              className={`rounded-[6px] px-3 py-1.5 text-[12px] transition-colors cursor-pointer ${
                scope === 'global' ? 'surface-active text-[#ededed] font-medium' : 'text-[#85858b] hover:text-[#ededed]'
              }`}
            >
              Entire network
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={scope === 'device'}
              onClick={() => setScope('device')}
              className={`rounded-[6px] px-3 py-1.5 text-[12px] transition-colors cursor-pointer ${
                scope === 'device' ? 'surface-active text-[#ededed] font-medium' : 'text-[#85858b] hover:text-[#ededed]'
              }`}
            >
              Per device
            </button>
          </div>

          {scope === 'device' && (
            <select
              aria-label="Select device to manage blocking policy"
              value={selectedDeviceId ?? ''}
              onChange={(e) => setSelectedDeviceId(Number(e.target.value))}
              className="h-9 min-w-[240px] rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            >
              {devices.map((d) => (
                <option key={d.id} value={d.id}>
                  {deviceDisplayName(d)} ({d.ip})
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="flex items-center gap-3 text-[12px]">
          {notice && <span className="text-[#4cc38a]">{notice}</span>}
          <span className="text-[#85858b] tabular-nums">
            {activeBlockedServices.length} service{activeBlockedServices.length === 1 ? '' : 's'} blocked
          </span>
        </div>
      </div>

      {error && (
        <div role="alert" className="rounded-xl border border-[#e5484d]/30 bg-[#e5484d]/10 px-4 py-2.5 text-[13px] text-[#f2a2a4]">
          {error}
        </div>
      )}

      {scope === 'device' && devProtected && (
        <div className="rounded-xl border border-[rgba(237,237,237,0.08)] bg-[#19191b] px-4 py-3 text-[13px] text-[#a1a1a6]">
          Protected infrastructure device — content blocking is disabled so homelab containers and DNS keep working.
        </div>
      )}

      {scope === 'device' && !devProtected && selectedDevice?.dns_bypass && (
        <div className="rounded-xl border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-2.5 text-[12px] text-[#ededed]/90">
          {deviceDisplayName(selectedDevice)} is currently bypassing AdGuard DNS. Per-device rules below will take effect once DNS queries go through AdGuard Home.
        </div>
      )}

      {/* Section 1: Adult & Safety Filters */}
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5 space-y-4">
        <div>
          <h2 className="text-[15px] font-medium text-[#ededed]">
            {scope === 'global'
              ? 'Adult, safety, and category filters (entire network)'
              : `Adult, safety, and category filters (${selectedDevice ? deviceDisplayName(selectedDevice) : 'Device'})`}
          </h2>
          <p className="text-[12px] text-[#85858b] mt-0.5">
            Enforced instantly through AdGuard Home DNS filtering
          </p>
        </div>

        {loading && !data ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="h-20 skeleton" />
            <div className="h-20 skeleton" />
            <div className="h-20 skeleton" />
          </div>
        ) : (
          <div className={`grid grid-cols-1 ${scope === 'global' ? 'md:grid-cols-2' : 'md:grid-cols-3'} gap-3`}>
            <button
              type="button"
              disabled={controlsDisabled}
              onClick={() =>
                scope === 'global'
                  ? updateGlobal({ parental_enabled: !adultEnabled }, `Adult filter ${!adultEnabled ? 'enabled' : 'disabled'}`)
                  : updateDevice({ parental_enabled: !adultEnabled }, `Adult filter ${!adultEnabled ? 'enabled' : 'disabled'} for device`)
              }
              className={`text-left rounded-xl border p-4 transition-colors cursor-pointer disabled:opacity-50 ${
                adultEnabled || adultInherited
                  ? 'border-[#e5484d]/40 bg-[#e5484d]/10'
                  : 'border-[rgba(237,237,237,0.08)] bg-[#141415] hover:border-[rgba(237,237,237,0.16)]'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-medium text-[#ededed]">Adult & pornographic sites</span>
                <span className={`text-[11px] font-medium ${adultEnabled || adultInherited ? 'text-[#f2a2a4]' : 'text-[#85858b]'}`}>
                  {adultInherited ? 'Inherited (Blocked)' : adultEnabled ? 'Blocked' : 'Allowed'}
                </span>
              </div>
              <p className="text-[12px] text-[#85858b] mt-1">
                AdGuard Parental filter for adult domains
              </p>
            </button>

            {scope === 'global' && (
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  updateGlobal(
                    { nsfw_list_enabled: !data?.global.nsfw_list_enabled },
                    `NSFW blocklist ${!data?.global.nsfw_list_enabled ? 'enabled' : 'disabled'}`,
                  )
                }
                className={`text-left rounded-xl border p-4 transition-colors cursor-pointer disabled:opacity-50 ${
                  data?.global.nsfw_list_enabled
                    ? 'border-[#e5484d]/40 bg-[#e5484d]/10'
                    : 'border-[rgba(237,237,237,0.08)] bg-[#141415] hover:border-[rgba(237,237,237,0.16)]'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-medium text-[#ededed]">HaGeZi NSFW blocklist</span>
                  <span className={`text-[11px] font-medium ${data?.global.nsfw_list_enabled ? 'text-[#f2a2a4]' : 'text-[#85858b]'}`}>
                    {data?.global.nsfw_list_enabled ? 'Active' : 'Off'}
                  </span>
                </div>
                <p className="text-[12px] text-[#85858b] mt-1 tabular-nums">
                  {data?.global.nsfw_list_rules_count
                    ? `${data.global.nsfw_list_rules_count.toLocaleString()} adult domains loaded`
                    : 'Adds curated adult/NSFW domain blocklist'}
                </p>
              </button>
            )}

            <button
              type="button"
              disabled={controlsDisabled}
              onClick={() =>
                scope === 'global'
                  ? updateGlobal({ safe_search_enabled: !safeSearchEnabled }, `Safe Search ${!safeSearchEnabled ? 'enabled' : 'disabled'}`)
                  : updateDevice({ safe_search_enabled: !safeSearchEnabled }, `Safe Search ${!safeSearchEnabled ? 'enabled' : 'disabled'} for device`)
              }
              className={`text-left rounded-xl border p-4 transition-colors cursor-pointer disabled:opacity-50 ${
                safeSearchEnabled || safeSearchInherited
                  ? 'border-[#4cc38a]/40 bg-[#4cc38a]/10'
                  : 'border-[rgba(237,237,237,0.08)] bg-[#141415] hover:border-[rgba(237,237,237,0.16)]'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-medium text-[#ededed]">Force Safe Search</span>
                <span className={`text-[11px] font-medium ${safeSearchEnabled || safeSearchInherited ? 'text-[#9de3c1]' : 'text-[#85858b]'}`}>
                  {safeSearchInherited ? 'Inherited (On)' : safeSearchEnabled ? 'On' : 'Off'}
                </span>
              </div>
              <p className="text-[12px] text-[#85858b] mt-1">
                Google, YouTube, Bing, DuckDuckGo, and Pixabay
              </p>
            </button>

            <button
              type="button"
              disabled={controlsDisabled}
              onClick={() => toggleSingleService('icloud_private_relay')}
              className={`text-left rounded-xl border p-4 transition-colors cursor-pointer disabled:opacity-50 ${
                scopePrivateRelayBlocked
                  ? 'border-[#e5484d]/40 bg-[#e5484d]/10'
                  : 'border-[rgba(237,237,237,0.08)] bg-[#141415] hover:border-[rgba(237,237,237,0.16)]'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-medium text-[#ededed]">iCloud Private Relay</span>
                <span className={`text-[11px] font-medium ${scopePrivateRelayBlocked ? 'text-[#f2a2a4]' : 'text-[#85858b]'}`}>
                  {scopePrivateRelayBlocked ? 'Blocked' : 'Allowed'}
                </span>
              </div>
              <p className="text-[12px] text-[#85858b] mt-1">
                Blocks Apple Private Relay so iOS/macOS use AdGuard DNS
              </p>
            </button>
          </div>
        )}

        {/* Category Bundles */}
        <div className="pt-2 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[13px] font-medium text-[#a1a1a6]">Service categories</h3>
            <div className="relative">
              <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#85858b]" aria-hidden="true" />
              <input
                type="search"
                value={svcSearch}
                onChange={(e) => setSvcSearch(e.target.value)}
                placeholder="Search 142 services"
                aria-label="Search AdGuard services"
                className="h-8 w-48 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          </div>

          {filteredCatalog.length > 0 && (
            <div className="rounded-xl border border-[rgba(237,237,237,0.08)] bg-[#141415] p-3 flex flex-wrap gap-1.5">
              {filteredCatalog.map((s) => {
                const blocked = activeBlockedSet.has(s.id)
                return (
                  <button
                    key={s.id}
                    type="button"
                    disabled={controlsDisabled}
                    onClick={() => toggleSingleService(s.id)}
                    className={`rounded-[6px] border px-2.5 py-1 text-[12px] cursor-pointer transition-colors disabled:opacity-50 ${
                      blocked
                        ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4]'
                        : 'border-[rgba(237,237,237,0.08)] bg-[#19191b] text-[#a1a1a6] hover:text-[#ededed]'
                    }`}
                  >
                    {blocked ? `Blocked · ${s.name}` : s.name}
                  </button>
                )
              })}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            {(data?.categories || []).map((cat) => {
              const blockedCount = cat.services.filter((id) => activeBlockedSet.has(id)).length
              const allBlocked = blockedCount === cat.services.length && cat.services.length > 0
              const expanded = Boolean(expandedCats[cat.id])
              return (
                <div
                  key={cat.id}
                  className={`rounded-xl border p-4 space-y-2.5 transition-colors ${
                    blockedCount > 0
                      ? 'border-[#e5484d]/30 bg-[#141415]'
                      : 'border-[rgba(237,237,237,0.08)] bg-[#141415]'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium text-[#ededed]">{cat.name}</div>
                      <div className="text-[12px] text-[#85858b] mt-0.5 tabular-nums">
                        {blockedCount} / {cat.services.length} blocked
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={controlsDisabled}
                      onClick={() => toggleCategory(cat.name, cat.services)}
                      className={`shrink-0 rounded-[6px] border px-2.5 py-1 text-[11px] font-medium cursor-pointer disabled:opacity-50 ${
                        allBlocked
                          ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4] hover:bg-[#e5484d]/25'
                          : 'border-[rgba(237,237,237,0.12)] bg-[#19191b] text-[#ededed] hover:bg-[#232325]'
                      }`}
                    >
                      {allBlocked ? 'Unblock all' : 'Block all'}
                    </button>
                  </div>

                  <p className="text-[12px] text-[#85858b] leading-snug">{cat.description}</p>

                  <button
                    type="button"
                    onClick={() => setExpandedCats((p) => ({ ...p, [cat.id]: !p[cat.id] }))}
                    className="inline-flex items-center gap-1 text-[11px] text-[#a1a1a6] hover:text-[#ededed] cursor-pointer"
                  >
                    {expanded ? <CaretUp size={12} aria-hidden="true" /> : <CaretDown size={12} aria-hidden="true" />}
                    <span>{expanded ? 'Hide services' : 'Choose individual services'}</span>
                  </button>

                  {expanded && (
                    <div className="flex flex-wrap gap-1.5 pt-1 border-t border-[rgba(237,237,237,0.06)]">
                      {cat.services.map((sid) => {
                        const isB = activeBlockedSet.has(sid)
                        const sname = serviceNameMap.get(sid) || sid
                        return (
                          <button
                            key={sid}
                            type="button"
                            disabled={controlsDisabled}
                            onClick={() => toggleSingleService(sid)}
                            className={`rounded-[6px] border px-2 py-0.5 text-[11px] cursor-pointer disabled:opacity-50 ${
                              isB
                                ? 'border-[#e5484d]/40 bg-[#e5484d]/15 text-[#f2a2a4]'
                                : 'border-[rgba(237,237,237,0.08)] bg-[#19191b] text-[#a1a1a6] hover:text-[#ededed]'
                            }`}
                          >
                            {sname}
                          </button>
                        )
                      })}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      </section>

      {/* Section 2: Custom Blocked Websites */}
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">Custom blocked websites</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              Applies to {scope === 'global' ? 'the entire network' : selectedDevice ? deviceDisplayName(selectedDevice) : 'selected device'}
            </p>
          </div>
          <select
            aria-label="Filter blocked websites"
            value={siteFilter}
            onChange={(e) => setSiteFilter(e.target.value as 'all' | 'global' | 'device')}
            className="h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed]"
          >
            <option value="all">All rules</option>
            <option value="global">Entire network</option>
            <option value="device">Selected device</option>
          </select>
        </div>

        <form onSubmit={handleAddWebsite} className="p-4 border-b border-[rgba(237,237,237,0.08)] flex flex-wrap items-center gap-2.5">
          <input
            required
            value={newDomain}
            onChange={(e) => setNewDomain(e.target.value)}
            placeholder="example.com or https://site.com"
            aria-label="Domain to block"
            className="flex-1 min-w-[200px] h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
          />
          <input
            value={newReason}
            onChange={(e) => setNewReason(e.target.value)}
            placeholder="Reason (optional)"
            aria-label="Reason for blocking"
            className="flex-1 min-w-[160px] h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
          />
          <button
            type="submit"
            disabled={controlsDisabled}
            className="btn-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-[12px] font-medium cursor-pointer disabled:opacity-60"
          >
            <Plus size={13} weight="bold" aria-hidden="true" />
            Block website
          </button>
        </form>

        <div className="divide-y divide-[rgba(237,237,237,0.06)] max-h-72 overflow-y-auto">
          {filteredWebsites.length === 0 ? (
            <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
              No custom websites blocked yet
            </div>
          ) : (
            filteredWebsites.map((w) => (
              <div key={w.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-[13px] hover:bg-[#232325]/50 transition-colors">
                <div className="min-w-0 flex flex-wrap items-center gap-2.5">
                  <span className="font-medium text-[#ededed]">{w.domain}</span>
                  <span
                    className={`rounded-[6px] border px-2 py-0.5 text-[11px] ${
                      w.scope === 'global'
                        ? 'border-[#e5484d]/30 bg-[#e5484d]/10 text-[#f2a2a4]'
                        : 'border-[#52a8ff]/30 bg-[#52a8ff]/10 text-[#9bc9ff]'
                    }`}
                  >
                    {w.scope === 'global' ? 'Entire network' : `${w.device_name || w.device_ip}`}
                  </span>
                  {w.reason && <span className="text-[12px] text-[#85858b]">{w.reason}</span>}
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="text-[12px] text-[#85858b] tabular-nums">{formatRelativeTime(w.created_at)}</span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleDeleteWebsite(w.id, w.domain)}
                    aria-label={`Unblock ${w.domain}`}
                    className="inline-flex items-center gap-1 rounded-[6px] px-2 py-1 text-[12px] text-[#85858b] hover:text-[#e5484d] hover:bg-[#232325] cursor-pointer"
                  >
                    <Trash size={14} aria-hidden="true" />
                    <span>Unblock</span>
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      </section>

      {/* Section 3: Custom Block Webpage & Live Preview */}
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">Custom blocked webpage</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              Customize the page served at <span className="text-[#a1a1a6]">/blocked</span> and choose AdGuard Home redirect mode
            </p>
          </div>
          <a
            href="/blocked?host=blocked-site.example"
            target="_blank"
            rel="noopener noreferrer"
            className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px]"
          >
            <span>Open live page</span>
            <ArrowSquareOut size={12} aria-hidden="true" />
          </a>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
          <form onSubmit={handleSaveBlockPage} className="lg:col-span-6 space-y-3">
            <div>
              <span className="block text-[12px] text-[#85858b] mb-1.5">AdGuard DNS blocking mode</span>
              <div className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5">
                <button
                  type="button"
                  onClick={() => setBpMode('default')}
                  className={`rounded-[6px] px-3 py-1.5 text-[12px] cursor-pointer ${
                    bpMode === 'default' ? 'surface-active text-[#ededed] font-medium' : 'text-[#85858b] hover:text-[#ededed]'
                  }`}
                >
                  Zero IP (0.0.0.0)
                </button>
                <button
                  type="button"
                  onClick={() => setBpMode('custom_ip')}
                  className={`rounded-[6px] px-3 py-1.5 text-[12px] cursor-pointer ${
                    bpMode === 'custom_ip' ? 'surface-active text-[#ededed] font-medium' : 'text-[#85858b] hover:text-[#ededed]'
                  }`}
                >
                  Custom block page IP
                </button>
              </div>
            </div>

            {bpMode === 'custom_ip' && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="bp-ip" className="block text-[12px] text-[#85858b] mb-1">Redirect IPv4 address</label>
                  <input
                    id="bp-ip"
                    value={bpIp}
                    onChange={(e) => setBpIp(e.target.value)}
                    placeholder="192.168.31.10"
                    className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] tabular-nums"
                  />
                </div>
                <div>
                  <label htmlFor="bp-ipv6" className="block text-[12px] text-[#85858b] mb-1">Redirect IPv6 address</label>
                  <input
                    id="bp-ipv6"
                    value={bpIpv6}
                    onChange={(e) => setBpIpv6(e.target.value)}
                    placeholder="Auto-detected host IPv6"
                    className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] tabular-nums"
                  />
                </div>
              </div>
            )}

            <div>
              <label htmlFor="bp-title" className="block text-[12px] text-[#85858b] mb-1">Headline</label>
              <input
                id="bp-title"
                value={bpTitle}
                onChange={(e) => setBpTitle(e.target.value)}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
              />
            </div>

            <div>
              <label htmlFor="bp-msg" className="block text-[12px] text-[#85858b] mb-1">Message</label>
              <textarea
                id="bp-msg"
                rows={2}
                value={bpMessage}
                onChange={(e) => setBpMessage(e.target.value)}
                className="w-full rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 py-2 text-[13px] text-[#ededed]"
              />
            </div>

            <div>
              <label htmlFor="bp-footer" className="block text-[12px] text-[#85858b] mb-1">Footer note</label>
              <input
                id="bp-footer"
                value={bpFooter}
                onChange={(e) => setBpFooter(e.target.value)}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex items-center gap-1.5">
                {ACCENT_OPTIONS.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => setBpAccent(a.id)}
                    className={`rounded-[6px] border px-2.5 py-1 text-[11px] cursor-pointer ${
                      bpAccent === a.id
                        ? 'border-[rgba(237,237,237,0.3)] bg-[#232325] text-[#ededed]'
                        : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#85858b]'
                    }`}
                  >
                    {a.label}
                  </button>
                ))}
              </div>

              <label className="inline-flex items-center gap-2 text-[12px] text-[#a1a1a6] cursor-pointer">
                <input
                  type="checkbox"
                  checked={bpShowDomain}
                  onChange={(e) => setBpShowDomain(e.target.checked)}
                />
                Show blocked domain
              </label>
            </div>

            <button
              type="submit"
              disabled={busy}
              className="btn-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-[12px] font-medium cursor-pointer disabled:opacity-60"
            >
              <Check size={14} weight="bold" aria-hidden="true" />
              Save block page
            </button>

            <div className="rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-3 text-[12px] text-[#a1a1a6] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-[#ededed]">Nginx Proxy Manager setup (for HTTP redirects)</span>
                <button
                  type="button"
                  onClick={copyRedirectUrl}
                  className="inline-flex items-center gap-1 text-[11px] text-[#52a8ff] hover:underline cursor-pointer"
                >
                  <Copy size={12} aria-hidden="true" />
                  <span>{copiedUrl ? 'Copied' : 'Copy URL'}</span>
                </button>
              </div>
              <p className="leading-relaxed text-[#85858b]">
                Because Nginx Proxy Manager owns port 80 on this server, set NPM Settings → Default Site → Redirect to{' '}
                <span className="text-[#ededed]">{blockPageUrl}</span> and switch mode above to Custom block page IP.
                HTTP domains show this page automatically; HTTPS sites fail at the TLS handshake because browsers reject self-signed certificates for third-party domains.
              </p>
            </div>
          </form>

          {/* Live WYSIWYG Preview */}
          <div className="lg:col-span-6 rounded-xl border border-[rgba(237,237,237,0.08)] bg-[#141415] p-6 flex items-center justify-center min-h-[340px]">
            <div className="w-full max-w-[380px] rounded-[14px] border border-[rgba(237,237,237,0.09)] bg-[#19191b] p-7 text-center">
              <div className="inline-flex items-center gap-2 text-[12px] text-[#a1a1a6] mb-5">
                <ShieldSlash size={16} aria-hidden="true" />
                <span>Kinetix Network Policy</span>
              </div>
              <div className="mb-3">
                <span
                  className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium border"
                  style={{ color: accentMeta.hex, background: accentMeta.bg, borderColor: accentMeta.border }}
                >
                  <span className="h-1.5 w-1.5 rounded-full" style={{ background: accentMeta.hex }} />
                  Blocked
                </span>
              </div>
              <div className="text-[17px] font-semibold text-[#ededed] leading-snug">
                {bpTitle || 'Access to this website is blocked'}
              </div>
              <p className="text-[12px] text-[#a1a1a6] mt-2 leading-relaxed">
                {bpMessage}
              </p>
              {bpShowDomain && (
                <div className="mt-4 rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] px-3 py-2.5">
                  <div className="text-[10px] text-[#85858b]">Blocked domain</div>
                  <div className="text-[13px] font-medium text-[#ededed] mt-0.5">blocked-site.example</div>
                </div>
              )}
              <p className="mt-5 pt-3 border-t border-[rgba(237,237,237,0.07)] text-[11px] text-[#85858b]">
                {bpFooter}
              </p>
            </div>
          </div>
        </div>
      </section>
    </div>
  )
}
