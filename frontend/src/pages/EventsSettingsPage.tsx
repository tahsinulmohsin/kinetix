import React, { useCallback, useEffect, useState } from 'react'
import { Check, CheckCircle, DownloadSimple, PencilSimple, Plus, Trash, UploadSimple, WarningCircle } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type {
  AdGuardStatus,
  EventItem,
  RouterProviderMeta,
  RouterStatus,
  ServiceRule,
  SettingsMap,
  SpeedtestStatus,
  TelemetryTarget,
} from '../types'
import { formatRelativeTime } from '../lib/format'

const DEFAULT_ROUTER_PROVIDERS: RouterProviderMeta[] = [
  { id: 'miwifi', name: 'Xiaomi MiWiFi', description: 'WAN speed, per-device usage, Wi-Fi signal, hostnames, PPPoE uptime, and pause.', capabilities: { wan_speed: true, per_device_bandwidth: true, wifi_signal: true, device_names: true, device_pause: true, wan_info: true }, fields: ['url', 'password'] },
  { id: 'openwrt', name: 'OpenWrt', description: 'Uses /ubus JSON-RPC for WAN speed, DHCP names, Wi-Fi signal, and WAN info.', capabilities: { wan_speed: true, per_device_bandwidth: false, wifi_signal: true, device_names: true, device_pause: false, wan_info: true }, fields: ['url', 'username', 'password', 'wan_iface'] },
  { id: 'mikrotik', name: 'MikroTik RouterOS', description: 'Uses RouterOS v7+ REST API for WAN speed, DHCP names, Wi-Fi signal, uptime, and pause.', capabilities: { wan_speed: true, per_device_bandwidth: false, wifi_signal: true, device_names: true, device_pause: true, wan_info: true }, fields: ['url', 'username', 'password', 'wan_iface'] },
  { id: 'asuswrt', name: 'AsusWRT / Merlin', description: 'Uses HTTP API for WAN counters, client names, Wi-Fi signal, and WAN IP.', capabilities: { wan_speed: true, per_device_bandwidth: false, wifi_signal: true, device_names: true, device_pause: false, wan_info: true }, fields: ['url', 'username', 'password'] },
  { id: 'snmp', name: 'SNMP v2c (Generic)', description: 'Works with pfSense, OPNsense, Ubiquiti, TP-Link, Linux gateways, and SNMPv2c routers.', capabilities: { wan_speed: true, per_device_bandwidth: false, wifi_signal: false, device_names: false, device_pause: false, wan_info: true }, fields: ['url', 'snmp_community', 'wan_iface'] },
  { id: 'none', name: 'None (Server interface only)', description: 'No router API required. Monitors the server interface while keeping DNS and discovery active.', capabilities: { wan_speed: false, per_device_bandwidth: false, wifi_signal: false, device_names: false, device_pause: false, wan_info: false }, fields: [] },
]

const CAP_LABELS: Array<[keyof RouterProviderMeta['capabilities'], string]> = [
  ['wan_speed', 'WAN speed'],
  ['per_device_bandwidth', 'Per-device usage'],
  ['wifi_signal', 'Wi-Fi signal'],
  ['device_names', 'Device names'],
  ['device_pause', 'Internet pause'],
  ['wan_info', 'WAN info'],
]

const TARGET_PRESETS: Array<{ name: string; target: string; probe_type: 'icmp' | 'http' | 'tcp'; role: 'service' | 'isp' }> = [
  { name: 'Jellyfin', target: 'http://127.0.0.1:8096/', probe_type: 'http', role: 'service' },
  { name: 'Home Assistant', target: 'http://127.0.0.1:8123/', probe_type: 'http', role: 'service' },
  { name: 'BDIX IPTV', target: 'http://127.0.0.1:8088/', probe_type: 'http', role: 'service' },
  { name: 'Speedtest Tracker', target: 'http://127.0.0.1:5454/api/healthcheck', probe_type: 'http', role: 'service' },
]

interface EventsSettingsPageProps {
  onEventsChanged: () => void
}

export function EventsSettingsPage({ onEventsChanged }: EventsSettingsPageProps) {
  const [events, setEvents] = useState<EventItem[]>([])
  const [sevFilter, setSevFilter] = useState('all')
  const [settings, setSettings] = useState<SettingsMap | null>(null)
  const [adguardStatus, setAdguardStatus] = useState<AdGuardStatus | null>(null)
  const [routerStatus, setRouterStatus] = useState<RouterStatus | null>(null)
  const [rules, setRules] = useState<ServiceRule[]>([])
  const [targets, setTargets] = useState<TelemetryTarget[]>([])

  const [agUrl, setAgUrl] = useState('')
  const [agUser, setAgUser] = useState('')
  const [agPass, setAgPass] = useState('')
  const [agThreshold, setAgThreshold] = useState('3')
  const [agTestRes, setAgTestRes] = useState<{ ok: boolean; message: string } | null>(null)
  const [agBusy, setAgBusy] = useState(false)
  const [saveMsg, setSaveMsg] = useState('')

  const [rtProviders, setRtProviders] = useState<RouterProviderMeta[]>(DEFAULT_ROUTER_PROVIDERS)
  const [rtProvider, setRtProvider] = useState('miwifi')
  const [rtUrl, setRtUrl] = useState('http://192.168.31.1')
  const [rtUser, setRtUser] = useState('')
  const [rtPass, setRtPass] = useState('')
  const [rtWanIface, setRtWanIface] = useState('')
  const [rtCommunity, setRtCommunity] = useState('')
  const [rtCap, setRtCap] = useState('200')
  const [rtBusy, setRtBusy] = useState(false)
  const [rtSaveMsg, setRtSaveMsg] = useState('')
  const [rtTestRes, setRtTestRes] = useState<{ ok: boolean; message: string } | null>(null)

  const [stStatus, setStStatus] = useState<SpeedtestStatus | null>(null)
  const [stUrl, setStUrl] = useState('http://127.0.0.1:5454')
  const [stToken, setStToken] = useState('')
  const [stMsg, setStMsg] = useState('')
  const [stBusy, setStBusy] = useState(false)

  const [quotaGb, setQuotaGb] = useState('15')
  const [speedMbps, setSpeedMbps] = useState('80')
  const [speedMins, setSpeedMins] = useState('3')
  const [alertMsg, setAlertMsg] = useState('')

  const [editingTargetId, setEditingTargetId] = useState<number | null>(null)
  const [backupMsg, setBackupMsg] = useState('')

  const [rulePat, setRulePat] = useState('')
  const [ruleSvc, setRuleSvc] = useState('')
  const [ruleCat, setRuleCat] = useState('Streaming')

  const [tgtName, setTgtName] = useState('')
  const [tgtAddr, setTgtAddr] = useState('')
  const [tgtType, setTgtType] = useState<'icmp' | 'http' | 'tcp'>('icmp')
  const [tgtRole, setTgtRole] = useState<'gateway' | 'isp' | 'service'>('service')

  const [curPass, setCurPass] = useState('')
  const [newPass, setNewPass] = useState('')
  const [pwMsg, setPwMsg] = useState('')

  const loadAll = useCallback(async () => {
    const [evRes, stRes, rlRes] = await Promise.all([
      apiFetch<{ events: EventItem[] }>(`/api/events?severity=${sevFilter}`),
      apiFetch<{ settings: SettingsMap; adguard_status: AdGuardStatus; router_status?: RouterStatus; router_providers?: RouterProviderMeta[]; speedtest_status?: SpeedtestStatus; ping_targets: TelemetryTarget[] }>('/api/settings'),
      apiFetch<{ rules: ServiceRule[] }>('/api/rules'),
    ])
    setEvents(evRes.events)
    setSettings(stRes.settings)
    setAdguardStatus(stRes.adguard_status)
    if (stRes.router_status) setRouterStatus(stRes.router_status)
    if (stRes.router_providers && stRes.router_providers.length > 0) setRtProviders(stRes.router_providers)
    if (stRes.speedtest_status) setStStatus(stRes.speedtest_status)
    setTargets(stRes.ping_targets)
    setAgUrl(stRes.settings.adguard_url || '')
    setAgUser(stRes.settings.adguard_user || '')
    setAgThreshold(stRes.settings.alert_failure_threshold || '3')
    setRtProvider(stRes.settings.router_provider || 'miwifi')
    setRtUrl(stRes.settings.router_url || 'http://192.168.31.1')
    setRtUser(stRes.settings.router_username || '')
    setRtWanIface(stRes.settings.router_wan_iface || '')
    setRtCap(stRes.settings.wan_capacity_mbps || '200')
    setStUrl(stRes.settings.speedtest_url || 'http://127.0.0.1:5454')
    setQuotaGb(stRes.settings.daily_device_quota_gb || '15')
    setSpeedMbps(stRes.settings.sustained_speed_mbps || '80')
    setSpeedMins(stRes.settings.sustained_speed_minutes || '3')
    setRules(rlRes.rules)
  }, [sevFilter])

  useEffect(() => {
    loadAll().catch(() => {})
  }, [loadAll])

  const ackEvent = async (id: number) => {
    await apiFetch(`/api/events/${id}/ack`, { method: 'POST' })
    setEvents((prev) => prev.map((e) => (e.id === id ? { ...e, acknowledged: 1 } : e)))
    onEventsChanged()
  }

  const dismissEvent = async (id: number) => {
    await apiFetch(`/api/events/${id}/dismiss`, { method: 'POST' })
    setEvents((prev) => prev.filter((e) => e.id !== id))
    onEventsChanged()
  }

  const ackAll = async () => {
    await apiFetch('/api/events/ack-all', { method: 'POST' })
    setEvents((prev) => prev.map((e) => ({ ...e, acknowledged: 1 })))
    onEventsChanged()
  }

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault()
    setAgBusy(true)
    setSaveMsg('')
    try {
      const payload: Record<string, string | number> = {
        adguard_url: agUrl,
        adguard_user: agUser,
        alert_failure_threshold: Number(agThreshold) || 3,
      }
      if (agPass) payload.adguard_pass = agPass
      const res = await apiFetch<{ settings: SettingsMap; adguard_status: AdGuardStatus }>('/api/settings', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      setSettings(res.settings)
      setAdguardStatus(res.adguard_status)
      setAgPass('')
      setSaveMsg('Saved')
    } finally {
      setAgBusy(false)
    }
  }

  const handleTestAdguard = async () => {
    setAgBusy(true)
    setAgTestRes(null)
    try {
      const res = await apiFetch<{ ok: boolean; message: string }>('/api/settings/adguard/test', {
        method: 'POST',
        body: JSON.stringify({ url: agUrl, user: agUser, password: agPass }),
      })
      setAgTestRes(res)
    } finally {
      setAgBusy(false)
    }
  }

  const handleSaveRouter = async (e: React.FormEvent) => {
    e.preventDefault()
    setRtBusy(true)
    setRtSaveMsg('')
    try {
      const payload: Record<string, string | number> = {
        router_provider: rtProvider,
        router_url: rtUrl,
        router_username: rtUser,
        router_wan_iface: rtWanIface,
        wan_capacity_mbps: Number(rtCap) || 200,
      }
      if (rtPass) payload.router_password = rtPass
      if (rtCommunity) payload.router_snmp_community = rtCommunity
      const res = await apiFetch<{ settings: SettingsMap; router_status?: RouterStatus }>('/api/settings', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      setSettings(res.settings)
      if (res.router_status) setRouterStatus(res.router_status)
      setRtPass('')
      setRtCommunity('')
      setRtSaveMsg('Saved')
    } finally {
      setRtBusy(false)
    }
  }

  const handleTestRouter = async () => {
    setRtBusy(true)
    setRtTestRes(null)
    try {
      const res = await apiFetch<{ ok: boolean; message: string }>('/api/settings/router/test', {
        method: 'POST',
        body: JSON.stringify({
          provider: rtProvider,
          url: rtUrl,
          username: rtUser,
          password: rtPass,
          wan_iface: rtWanIface,
          snmp_community: rtCommunity,
        }),
      })
      setRtTestRes(res)
    } finally {
      setRtBusy(false)
    }
  }

  const selectedRouterMeta = rtProviders.find((p) => p.id === rtProvider) || rtProviders[0]
  const showRtField = (field: string) => selectedRouterMeta?.fields?.includes(field) ?? false

  const handleAddRule = async (e: React.FormEvent) => {
    e.preventDefault()
    await apiFetch('/api/rules', {
      method: 'POST',
      body: JSON.stringify({ pattern: rulePat, service_name: ruleSvc, category: ruleCat, enabled: true }),
    })
    setRulePat('')
    setRuleSvc('')
    const rl = await apiFetch<{ rules: ServiceRule[] }>('/api/rules')
    setRules(rl.rules)
  }

  const handleDeleteRule = async (id: number) => {
    await apiFetch(`/api/rules/${id}`, { method: 'DELETE' })
    setRules((prev) => prev.filter((r) => r.id !== id))
  }

  const handleAddTarget = async (e: React.FormEvent) => {
    e.preventDefault()
    if (editingTargetId !== null) {
      await apiFetch(`/api/targets/${editingTargetId}`, {
        method: 'PUT',
        body: JSON.stringify({ name: tgtName, target: tgtAddr, probe_type: tgtType, role: tgtRole, enabled: true }),
      })
      setEditingTargetId(null)
    } else {
      await apiFetch('/api/targets', {
        method: 'POST',
        body: JSON.stringify({ name: tgtName, target: tgtAddr, probe_type: tgtType, role: tgtRole, enabled: true }),
      })
    }
    setTgtName('')
    setTgtAddr('')
    const st = await apiFetch<{ ping_targets: TelemetryTarget[] }>('/api/settings')
    setTargets(st.ping_targets)
  }

  const handleToggleTarget = async (t: TelemetryTarget) => {
    await apiFetch(`/api/targets/${t.id}`, {
      method: 'PUT',
      body: JSON.stringify({
        name: t.name,
        target: t.target,
        probe_type: t.probe_type,
        role: t.role,
        enabled: !(t.enabled ?? 1),
      }),
    })
    const st = await apiFetch<{ ping_targets: TelemetryTarget[] }>('/api/settings')
    setTargets(st.ping_targets)
  }

  const handleSaveSpeedtest = async (e: React.FormEvent) => {
    e.preventDefault()
    setStBusy(true)
    setStMsg('')
    try {
      const payload: Record<string, string> = { speedtest_url: stUrl }
      if (stToken) payload.speedtest_token = stToken
      const res = await apiFetch<{ settings: SettingsMap; speedtest_status?: SpeedtestStatus }>('/api/settings', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      setSettings(res.settings)
      if (res.speedtest_status) setStStatus(res.speedtest_status)
      setStToken('')
      setStMsg('Saved')
    } finally {
      setStBusy(false)
    }
  }

  const handleTestSpeedtest = async () => {
    setStBusy(true)
    setStMsg('')
    try {
      const res = await apiFetch<{ ok: boolean; status: SpeedtestStatus; message: string }>('/api/settings/speedtest/test', {
        method: 'POST',
      })
      setStStatus(res.status)
      setStMsg(res.message)
    } finally {
      setStBusy(false)
    }
  }

  const handleSaveThresholds = async (e: React.FormEvent) => {
    e.preventDefault()
    setAlertMsg('')
    await apiFetch('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({
        daily_device_quota_gb: Number(quotaGb) || 0,
        sustained_speed_mbps: Number(speedMbps) || 0,
        sustained_speed_minutes: Number(speedMins) || 3,
      }),
    })
    setAlertMsg('Thresholds saved')
  }

  const handleExportBackup = async () => {
    setBackupMsg('')
    const data = await apiFetch<Record<string, unknown>>('/api/backup/export')
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `kinetix-backup-${new Date().toISOString().slice(0, 10)}.json`
    a.click()
    URL.revokeObjectURL(url)
    setBackupMsg('Backup exported')
  }

  const handleImportBackup = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setBackupMsg('')
    try {
      const parsed = JSON.parse(await file.text())
      const res = await apiFetch<{ ok: boolean; restored: Record<string, number> }>('/api/backup/import', {
        method: 'POST',
        body: JSON.stringify(parsed),
      })
      const r = res.restored
      setBackupMsg(`Restored ${r.devices} devices, ${r.service_rules} rules, ${r.ping_targets} targets`)
      await loadAll()
    } catch (err) {
      setBackupMsg(err instanceof Error ? err.message : 'Invalid backup file')
    } finally {
      e.target.value = ''
    }
  }

  const handleDeleteTarget = async (id: number) => {
    await apiFetch(`/api/targets/${id}`, { method: 'DELETE' })
    setTargets((prev) => prev.filter((t) => t.id !== id))
  }

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault()
    setPwMsg('')
    try {
      await apiFetch('/api/auth/password', {
        method: 'POST',
        body: JSON.stringify({ current_password: curPass, new_password: newPass }),
      })
      setCurPass('')
      setNewPass('')
      setPwMsg('Password updated')
    } catch (err) {
      setPwMsg(err instanceof Error ? err.message : 'Password update failed')
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
          <h2 className="text-[15px] font-medium text-[#ededed]">Events and alerts</h2>
          <div className="flex items-center gap-2">
            <select
              aria-label="Filter events by severity"
              value={sevFilter}
              onChange={(e) => setSevFilter(e.target.value)}
              className="h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed]"
            >
              <option value="all">All severities</option>
              <option value="critical">Critical</option>
              <option value="warning">Warning</option>
              <option value="info">Info</option>
            </select>
            <button
              type="button"
              onClick={ackAll}
              className="btn-secondary h-8 rounded-lg px-3 text-[12px] cursor-pointer"
            >
              Acknowledge all
            </button>
          </div>
        </div>

        <div className="divide-y divide-[rgba(237,237,237,0.06)] max-h-80 overflow-y-auto">
          {events.length === 0 ? (
            <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
              No active events
            </div>
          ) : (
            events.map((ev) => {
              const sevColor =
                ev.severity === 'critical'
                  ? 'text-[#e5484d]'
                  : ev.severity === 'warning'
                    ? 'text-[#e5a93c]'
                    : 'text-[#52a8ff]'
              const dotColor =
                ev.severity === 'critical'
                  ? 'bg-[#e5484d]'
                  : ev.severity === 'warning'
                    ? 'bg-[#e5a93c]'
                    : 'bg-[#52a8ff]'
              return (
                <div
                  key={ev.id}
                  className={`flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-5 py-3 text-[13px] ${
                    ev.acknowledged ? 'opacity-60' : ''
                  }`}
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <span className={`inline-flex items-center gap-1.5 text-[12px] capitalize ${sevColor}`}>
                        <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} aria-hidden="true" />
                        {ev.severity}
                      </span>
                      <span className="font-medium text-[#ededed]">{ev.title}</span>
                      <span className="font-mono-data text-[12px] text-[#85858b]">
                        {formatRelativeTime(ev.ts)}
                      </span>
                    </div>
                    {ev.detail && <div className="text-[12px] text-[#a1a1a6]">{ev.detail}</div>}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {!ev.acknowledged && (
                      <button
                        type="button"
                        onClick={() => ackEvent(ev.id)}
                        className="btn-secondary rounded-[6px] px-2.5 py-1 text-[12px] cursor-pointer"
                      >
                        Ack
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => dismissEvent(ev.id)}
                      className="rounded-[6px] px-2.5 py-1 text-[12px] text-[#85858b] hover:text-[#e5484d] hover:bg-[#232325] transition-colors cursor-pointer"
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              )
            })
          )}
        </div>
      </section>

      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
        <div className="flex items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">AdGuard Home connection</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              Polls <code className="font-mono-data">/control/querylog</code> and <code className="font-mono-data">/control/stats</code>
              {settings?.adguard_has_pass ? ' · password saved' : ''}
            </p>
          </div>
          {adguardStatus && (
            <span
              className={`inline-flex items-center gap-1.5 text-[12px] capitalize ${
                adguardStatus.state === 'connected' ? 'text-[#4cc38a]' : 'text-[#e5a93c]'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  adguardStatus.state === 'connected' ? 'bg-[#4cc38a]' : 'bg-[#e5a93c]'
                }`}
                aria-hidden="true"
              />
              {adguardStatus.state.replace('_', ' ')}
            </span>
          )}
        </div>

        <form onSubmit={handleSaveSettings} className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
          <div>
            <label htmlFor="ag-url" className="block text-[12px] text-[#85858b] mb-1">URL</label>
            <input
              id="ag-url"
              value={agUrl}
              onChange={(e) => setAgUrl(e.target.value)}
              placeholder="http://127.0.0.1:8080"
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="ag-user" className="block text-[12px] text-[#85858b] mb-1">Username</label>
            <input
              id="ag-user"
              value={agUser}
              onChange={(e) => setAgUser(e.target.value)}
              placeholder="admin"
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="ag-pass" className="block text-[12px] text-[#85858b] mb-1">Password</label>
            <input
              id="ag-pass"
              type="password"
              value={agPass}
              onChange={(e) => setAgPass(e.target.value)}
              placeholder={settings?.adguard_has_pass ? 'Keep existing password' : 'Enter password'}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor="ag-thresh" className="block text-[12px] text-[#85858b] mb-1">Debounce failures</label>
            <input
              id="ag-thresh"
              type="number"
              min={1}
              max={20}
              value={agThreshold}
              onChange={(e) => setAgThreshold(e.target.value)}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>

          <div className="md:col-span-2 lg:col-span-4 flex flex-wrap items-center gap-2.5 pt-1">
            <button
              type="submit"
              disabled={agBusy}
              className="btn-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
            >
              <Check size={14} weight="bold" aria-hidden="true" />
              Save settings
            </button>
            <button
              type="button"
              onClick={handleTestAdguard}
              disabled={agBusy}
              className="btn-secondary h-9 rounded-lg px-4 text-[12px] font-medium cursor-pointer"
            >
              Test connection
            </button>
            {saveMsg && <span className="text-[12px] text-[#4cc38a]">{saveMsg}</span>}
          </div>
        </form>

        {agTestRes && (
          <div
            className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-2 text-[12px] ${
              agTestRes.ok
                ? 'border-[#4cc38a]/30 bg-[#4cc38a]/10 text-[#9de3c1]'
                : 'border-[#e5484d]/30 bg-[#e5484d]/10 text-[#f2a2a4]'
            }`}
          >
            {agTestRes.ok ? <CheckCircle size={15} aria-hidden="true" /> : <WarningCircle size={15} aria-hidden="true" />}
            <span>{agTestRes.message}</span>
          </div>
        )}
      </section>

      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
        <div className="flex items-center justify-between gap-2 mb-3">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">Router integration</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              {selectedRouterMeta?.description || 'Optional router connector for WAN speed, Wi-Fi signal, and controls'}
            </p>
          </div>
          {routerStatus && (
            <span
              className={`inline-flex items-center gap-1.5 text-[12px] capitalize shrink-0 ${
                routerStatus.state === 'connected'
                  ? 'text-[#4cc38a]'
                  : routerStatus.state === 'disabled'
                    ? 'text-[#85858b]'
                    : 'text-[#e5a93c]'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  routerStatus.state === 'connected'
                    ? 'bg-[#4cc38a]'
                    : routerStatus.state === 'disabled'
                      ? 'bg-[#85858b]'
                      : 'bg-[#e5a93c]'
                }`}
                aria-hidden="true"
              />
              {routerStatus.state.replace('_', ' ')}
            </span>
          )}
        </div>

        {selectedRouterMeta && (
          <div className="flex flex-wrap gap-1.5 mb-4">
            {CAP_LABELS.map(([key, label]) => {
              const supported = selectedRouterMeta.capabilities[key]
              return (
                <span
                  key={key}
                  className={`rounded-[6px] border px-2 py-0.5 text-[11px] ${
                    supported
                      ? 'border-[#4cc38a]/30 bg-[#4cc38a]/10 text-[#9de3c1]'
                      : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#525257]'
                  }`}
                >
                  {label}
                </span>
              )
            })}
          </div>
        )}

        <form onSubmit={handleSaveRouter} className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <div>
            <label htmlFor="rt-provider" className="block text-[12px] text-[#85858b] mb-1">Router type</label>
            <select
              id="rt-provider"
              value={rtProvider}
              onChange={(e) => {
                setRtProvider(e.target.value)
                setRtTestRes(null)
              }}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[13px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            >
              {rtProviders.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </div>

          {showRtField('url') && (
            <div>
              <label htmlFor="rt-url" className="block text-[12px] text-[#85858b] mb-1">
                {rtProvider === 'snmp' ? 'Router IP / host' : 'Router URL'}
              </label>
              <input
                id="rt-url"
                value={rtUrl}
                onChange={(e) => setRtUrl(e.target.value)}
                placeholder={rtProvider === 'snmp' ? '192.168.1.1' : 'http://192.168.1.1'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          )}

          {showRtField('username') && (
            <div>
              <label htmlFor="rt-user" className="block text-[12px] text-[#85858b] mb-1">Username</label>
              <input
                id="rt-user"
                value={rtUser}
                onChange={(e) => setRtUser(e.target.value)}
                placeholder={rtProvider === 'openwrt' ? 'root' : 'admin'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          )}

          {showRtField('password') && (
            <div>
              <label htmlFor="rt-pass" className="block text-[12px] text-[#85858b] mb-1">Admin password</label>
              <input
                id="rt-pass"
                type="password"
                value={rtPass}
                onChange={(e) => setRtPass(e.target.value)}
                placeholder={settings?.router_has_pass ? 'Keep existing password' : 'Enter router password'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          )}

          {showRtField('snmp_community') && (
            <div>
              <label htmlFor="rt-comm" className="block text-[12px] text-[#85858b] mb-1">SNMPv2c community</label>
              <input
                id="rt-comm"
                type="password"
                value={rtCommunity}
                onChange={(e) => setRtCommunity(e.target.value)}
                placeholder={settings?.router_has_community ? 'Keep saved community' : 'public'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          )}

          {showRtField('wan_iface') && (
            <div>
              <label htmlFor="rt-iface" className="block text-[12px] text-[#85858b] mb-1">WAN interface (optional)</label>
              <input
                id="rt-iface"
                value={rtWanIface}
                onChange={(e) => setRtWanIface(e.target.value)}
                placeholder={rtProvider === 'openwrt' ? 'wan' : rtProvider === 'mikrotik' ? 'ether1 or pppoe-out1' : 'auto'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
          )}

          <div>
            <label htmlFor="rt-cap" className="block text-[12px] text-[#85858b] mb-1">WAN capacity (Mbps)</label>
            <input
              id="rt-cap"
              type="number"
              min={1}
              max={10000}
              value={rtCap}
              onChange={(e) => setRtCap(e.target.value)}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>

          <div className="md:col-span-3 flex flex-wrap items-center gap-2.5 pt-1">
            <button
              type="submit"
              disabled={rtBusy}
              className="btn-primary inline-flex h-9 items-center gap-1.5 rounded-lg px-4 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
            >
              <Check size={14} weight="bold" aria-hidden="true" />
              Save router
            </button>
            <button
              type="button"
              onClick={handleTestRouter}
              disabled={rtBusy || rtProvider === 'none'}
              className="btn-secondary h-9 rounded-lg px-4 text-[12px] font-medium cursor-pointer disabled:opacity-40"
            >
              Test connection
            </button>
            {rtSaveMsg && <span className="text-[12px] text-[#4cc38a]">{rtSaveMsg}</span>}
          </div>
        </form>

        {rtTestRes && (
          <div
            className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-2 text-[12px] ${
              rtTestRes.ok
                ? 'border-[#4cc38a]/30 bg-[#4cc38a]/10 text-[#9de3c1]'
                : 'border-[#e5484d]/30 bg-[#e5484d]/10 text-[#f2a2a4]'
            }`}
          >
            {rtTestRes.ok ? <CheckCircle size={15} aria-hidden="true" /> : <WarningCircle size={15} aria-hidden="true" />}
            <span>{rtTestRes.message}</span>
          </div>
        )}
      </section>

      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
          <h2 className="text-[15px] font-medium text-[#ededed]">Service mapping rules ({rules.length})</h2>
          <p className="text-[12px] text-[#85858b] mt-0.5">
            Maps domains into labels using suffixes or wildcards like <code className="font-mono-data">*.vivo.com.cn</code>
          </p>
        </div>

        <form onSubmit={handleAddRule} className="p-4 border-b border-[rgba(237,237,237,0.08)] flex flex-wrap items-center gap-2.5">
          <input
            required
            value={rulePat}
            onChange={(e) => setRulePat(e.target.value)}
            placeholder="*.twitch.tv"
            className="flex-1 min-w-[180px] h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed]"
          />
          <input
            required
            value={ruleSvc}
            onChange={(e) => setRuleSvc(e.target.value)}
            placeholder="Service label"
            className="flex-1 min-w-[150px] h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
          />
          <input
            required
            value={ruleCat}
            onChange={(e) => setRuleCat(e.target.value)}
            placeholder="Category"
            className="w-36 h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
          />
          <button
            type="submit"
            className="btn-primary inline-flex h-9 items-center gap-1 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer"
          >
            <Plus size={13} weight="bold" aria-hidden="true" />
            Add rule
          </button>
        </form>

        <div className="max-h-72 overflow-y-auto divide-y divide-[rgba(237,237,237,0.06)]">
          {rules.map((r) => (
            <div key={r.id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-[13px] hover:bg-[#232325]/50 transition-colors">
              <div className="flex items-center gap-3 min-w-0 flex-wrap">
                <code className="font-mono-data text-[#ededed]">{r.pattern}</code>
                <span className="rounded-[6px] border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2 py-0.5 text-[12px] text-[#a1a1a6]">
                  {r.service_name}
                </span>
                <span className="text-[12px] text-[#85858b]">{r.category}</span>
              </div>
              <button
                type="button"
                onClick={() => handleDeleteRule(r.id)}
                aria-label={`Delete rule ${r.pattern}`}
                className="text-[#85858b] hover:text-[#e5484d] p-1 transition-colors cursor-pointer"
              >
                <Trash size={14} aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="flex items-center justify-between gap-2 mb-4">
            <div>
              <h2 className="text-[15px] font-medium text-[#ededed]">Speedtest Tracker</h2>
              <p className="text-[12px] text-[#85858b] mt-0.5">
                Syncs latest run automatically; add a token for full history
                {settings?.speedtest_has_token ? ' · token saved' : ''}
              </p>
            </div>
            {stStatus && (
              <span className={`text-[12px] capitalize ${stStatus.state === 'connected' ? 'text-[#4cc38a]' : 'text-[#e5a93c]'}`}>
                {stStatus.state}
              </span>
            )}
          </div>
          <form onSubmit={handleSaveSpeedtest} className="space-y-3">
            <div>
              <label htmlFor="st-url" className="block text-[12px] text-[#85858b] mb-1">URL</label>
              <input
                id="st-url"
                value={stUrl}
                onChange={(e) => setStUrl(e.target.value)}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
              />
            </div>
            <div>
              <label htmlFor="st-tok" className="block text-[12px] text-[#85858b] mb-1">API token (optional)</label>
              <input
                id="st-tok"
                type="password"
                value={stToken}
                onChange={(e) => setStToken(e.target.value)}
                placeholder={settings?.speedtest_has_token ? 'Keep existing token' : 'Optional Bearer token'}
                className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
              />
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button type="submit" disabled={stBusy} className="btn-primary h-9 rounded-lg px-4 text-[12px] font-medium cursor-pointer disabled:opacity-60">
                Save
              </button>
              <button type="button" disabled={stBusy} onClick={handleTestSpeedtest} className="btn-secondary h-9 rounded-lg px-4 text-[12px] cursor-pointer disabled:opacity-60">
                Sync now
              </button>
              {stMsg && <span className="text-[12px] text-[#a1a1a6]">{stMsg}</span>}
            </div>
          </form>
        </section>

        <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <h2 className="text-[15px] font-medium text-[#ededed]">Bandwidth alert thresholds</h2>
          <p className="text-[12px] text-[#85858b] mt-0.5 mb-4">
            Set to 0 to disable either in-app alert
          </p>
          <form onSubmit={handleSaveThresholds} className="space-y-3">
            <div className="grid grid-cols-3 gap-2.5">
              <div>
                <label htmlFor="th-quota" className="block text-[12px] text-[#85858b] mb-1">Daily GB / device</label>
                <input
                  id="th-quota"
                  type="number"
                  min={0}
                  step="1"
                  value={quotaGb}
                  onChange={(e) => setQuotaGb(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="th-mbps" className="block text-[12px] text-[#85858b] mb-1">Sustained Mbps</label>
                <input
                  id="th-mbps"
                  type="number"
                  min={0}
                  step="5"
                  value={speedMbps}
                  onChange={(e) => setSpeedMbps(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] tabular-nums"
                />
              </div>
              <div>
                <label htmlFor="th-mins" className="block text-[12px] text-[#85858b] mb-1">Duration (min)</label>
                <input
                  id="th-mins"
                  type="number"
                  min={1}
                  max={120}
                  value={speedMins}
                  onChange={(e) => setSpeedMins(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed] tabular-nums"
                />
              </div>
            </div>
            <div className="flex items-center gap-3 pt-1">
              <button type="submit" className="btn-secondary h-9 rounded-lg px-4 text-[12px] font-medium cursor-pointer">
                Save thresholds
              </button>
              {alertMsg && <span className="text-[12px] text-[#4cc38a]">{alertMsg}</span>}
            </div>
          </form>
        </section>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
          <div className="px-5 py-4 border-b border-[rgba(237,237,237,0.08)] flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-[15px] font-medium text-[#ededed]">Probe targets</h2>
            <div className="flex flex-wrap items-center gap-1.5">
              {TARGET_PRESETS.map((p) => (
                <button
                  key={p.name}
                  type="button"
                  onClick={() => {
                    setEditingTargetId(null)
                    setTgtName(p.name)
                    setTgtAddr(p.target)
                    setTgtType(p.probe_type)
                    setTgtRole(p.role)
                  }}
                  className="rounded-[6px] border border-[rgba(237,237,237,0.08)] bg-[#141415] px-2 py-0.5 text-[11px] text-[#a1a1a6] hover:text-[#ededed] cursor-pointer"
                >
                  + {p.name}
                </button>
              ))}
            </div>
          </div>
          <form onSubmit={handleAddTarget} className="p-4 border-b border-[rgba(237,237,237,0.08)] grid grid-cols-2 gap-2.5">
            <input
              required
              value={tgtName}
              onChange={(e) => setTgtName(e.target.value)}
              placeholder="Name"
              className="h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
            />
            <input
              required
              value={tgtAddr}
              onChange={(e) => setTgtAddr(e.target.value)}
              placeholder="IP, URL, or host:port"
              className="h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] font-mono-data text-[#ededed]"
            />
            <select
              value={tgtType}
              onChange={(e) => setTgtType(e.target.value as 'icmp' | 'http' | 'tcp')}
              className="h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[13px] text-[#ededed]"
            >
              <option value="icmp">ICMP ping</option>
              <option value="http">HTTP/HTTPS</option>
              <option value="tcp">TCP port</option>
            </select>
            <div className="flex gap-2">
              <select
                value={tgtRole}
                onChange={(e) => setTgtRole(e.target.value as 'gateway' | 'isp' | 'service')}
                className="flex-1 h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2.5 text-[13px] text-[#ededed]"
              >
                <option value="service">Service</option>
                <option value="isp">ISP</option>
                <option value="gateway">Gateway</option>
              </select>
              <button
                type="submit"
                className="btn-primary h-9 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer"
              >
                {editingTargetId !== null ? 'Save' : 'Add'}
              </button>
              {editingTargetId !== null && (
                <button
                  type="button"
                  onClick={() => {
                    setEditingTargetId(null)
                    setTgtName('')
                    setTgtAddr('')
                  }}
                  className="btn-secondary h-9 rounded-lg px-2.5 text-[12px] cursor-pointer"
                >
                  Cancel
                </button>
              )}
            </div>
          </form>
          <div className="divide-y divide-[rgba(237,237,237,0.06)]">
            {targets.map((t) => {
              const enabled = (t.enabled ?? 1) === 1
              return (
                <div key={t.id} className={`flex items-center justify-between gap-2 px-5 py-2.5 text-[13px] ${enabled ? '' : 'opacity-50'}`}>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-medium text-[#ededed]">{t.name}</span>
                      {t.uptime_7d_pct !== null && t.uptime_7d_pct !== undefined && (
                        <span className={`text-[11px] tabular-nums ${t.uptime_7d_pct >= 99 ? 'text-[#4cc38a]' : 'text-[#e5a93c]'}`}>
                          {t.uptime_7d_pct.toFixed(1)}% 7d
                        </span>
                      )}
                    </div>
                    <div className="text-[12px] text-[#85858b] truncate">
                      {t.target} · {t.probe_type} · {t.role}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      onClick={() => handleToggleTarget(t)}
                      className="rounded-[6px] border border-[rgba(237,237,237,0.08)] bg-[#141415] px-2 py-0.5 text-[11px] text-[#a1a1a6] cursor-pointer"
                    >
                      {enabled ? 'On' : 'Off'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingTargetId(t.id)
                        setTgtName(t.name)
                        setTgtAddr(t.target)
                        setTgtType(t.probe_type)
                        setTgtRole(t.role)
                      }}
                      aria-label={`Edit target ${t.name}`}
                      className="text-[#85858b] hover:text-[#ededed] p-1 cursor-pointer"
                    >
                      <PencilSimple size={14} aria-hidden="true" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteTarget(t.id)}
                      aria-label={`Delete target ${t.name}`}
                      className="text-[#85858b] hover:text-[#e5484d] p-1 transition-colors cursor-pointer"
                    >
                      <Trash size={14} aria-hidden="true" />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>

        <div className="space-y-4">
          <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
            <h2 className="text-[15px] font-medium text-[#ededed]">Backup and restore</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5 mb-4">
              Exports custom device names, tags, service rules, and probe targets (no passwords or tokens).
            </p>
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={handleExportBackup}
                className="btn-secondary inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer"
              >
                <DownloadSimple size={14} aria-hidden="true" />
                Export JSON
              </button>
              <label className="btn-secondary inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-[12px] font-medium cursor-pointer">
                <UploadSimple size={14} aria-hidden="true" />
                Import JSON
                <input type="file" accept="application/json,.json" onChange={handleImportBackup} className="hidden" />
              </label>
              {backupMsg && <span className="text-[12px] text-[#4cc38a]">{backupMsg}</span>}
            </div>
          </section>

          <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
            <h2 className="text-[15px] font-medium text-[#ededed] mb-4">Dashboard password</h2>
            <form onSubmit={handlePasswordChange} className="space-y-3">
              <div>
                <label htmlFor="pw-cur" className="block text-[12px] text-[#85858b] mb-1">Current password</label>
                <input
                  id="pw-cur"
                  type="password"
                  required
                  value={curPass}
                  onChange={(e) => setCurPass(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
                />
              </div>
              <div>
                <label htmlFor="pw-new" className="block text-[12px] text-[#85858b] mb-1">New password (min 8 characters)</label>
                <input
                  id="pw-new"
                  type="password"
                  required
                  minLength={8}
                  value={newPass}
                  onChange={(e) => setNewPass(e.target.value)}
                  className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[13px] text-[#ededed]"
                />
              </div>
              <div className="flex items-center gap-3 pt-1">
                <button
                  type="submit"
                  className="btn-secondary h-9 rounded-lg px-4 text-[12px] font-medium cursor-pointer"
                >
                  Update password
                </button>
                {pwMsg && <span className="text-[12px] text-[#a1a1a6]">{pwMsg}</span>}
              </div>
            </form>
          </section>
        </div>
      </div>
    </div>
  )
}
