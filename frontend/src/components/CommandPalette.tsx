import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowsClockwise,
  Bell,
  ChartBar,
  Devices,
  DownloadSimple,
  Globe,
  HardDrives,
  MagnifyingGlass,
  Pulse,
  ShieldCheck,
  ShieldSlash,
} from '@phosphor-icons/react'
import type { ContainerInfo, DeviceActiveServices, DeviceInfo, TabId } from '../types'
import { deviceDisplayName } from '../lib/format'

interface PaletteItem {
  id: string
  group: string
  title: string
  subtitle: string
  icon: React.ReactNode
  run: () => void
}

interface CommandPaletteProps {
  open: boolean
  onClose: () => void
  devices: DeviceInfo[]
  containers: ContainerInfo[]
  activeDevices: DeviceActiveServices[]
  onNavigate: (tab: TabId) => void
  onOpenDevice: (deviceId: number) => void
  onOpenContainerLogs: (container: ContainerInfo) => void
  onSearchActivity: (query: string) => void
  onQuickAction: (action: 'scan' | 'sync_names' | 'refresh_isp' | 'refresh_speedtest' | 'export_backup') => void
}

export function CommandPalette({
  open,
  onClose,
  devices,
  containers,
  activeDevices,
  onNavigate,
  onOpenDevice,
  onOpenContainerLogs,
  onSearchActivity,
  onQuickAction,
}: CommandPaletteProps) {
  const [query, setQuery] = useState('')
  const [idx, setIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement | null>(null)

  useEffect(() => {
    if (open) {
      setQuery('')
      setIdx(0)
      setTimeout(() => inputRef.current?.focus(), 20)
    }
  }, [open])

  const allItems = useMemo<PaletteItem[]>(() => {
    const items: PaletteItem[] = [
      { id: 'tab-overview', group: 'Navigate', title: 'Overview', subtitle: 'Health, ISP, vitals, speed, containers', icon: <Pulse size={15} />, run: () => onNavigate('overview') },
      { id: 'tab-bandwidth', group: 'Navigate', title: 'Bandwidth usage', subtitle: 'Session, hourly, weekly, monthly, custom slabs', icon: <ChartBar size={15} />, run: () => onNavigate('bandwidth') },
      { id: 'tab-activity', group: 'Navigate', title: 'Active services', subtitle: 'Live DNS feed and domain allow/block', icon: <ShieldCheck size={15} />, run: () => onNavigate('activity') },
      { id: 'tab-devices', group: 'Navigate', title: 'Devices', subtitle: 'Inventory, Wi-Fi signal, pause and service blocking', icon: <Devices size={15} />, run: () => onNavigate('devices') },
      { id: 'tab-blocking', group: 'Navigate', title: 'Content blocking', subtitle: 'Adult filter, categories, custom websites, and block page', icon: <ShieldSlash size={15} />, run: () => onNavigate('blocking') },
      { id: 'tab-settings', group: 'Navigate', title: 'Events and settings', subtitle: 'Alerts, AdGuard, router, targets, backup', icon: <Bell size={15} />, run: () => onNavigate('settings') },

      { id: 'act-scan', group: 'Actions', title: 'Scan LAN network', subtitle: 'Discover new devices via ARP scan', icon: <ArrowsClockwise size={15} />, run: () => onQuickAction('scan') },
      { id: 'act-sync-names', group: 'Actions', title: 'Sync device names from router', subtitle: 'Pull hostnames from Xiaomi RA67', icon: <ArrowsClockwise size={15} />, run: () => onQuickAction('sync_names') },
      { id: 'act-isp', group: 'Actions', title: 'Refresh ISP and WAN session', subtitle: 'Re-check public IP and PPPoE uptime', icon: <Globe size={15} />, run: () => onQuickAction('refresh_isp') },
      { id: 'act-st', group: 'Actions', title: 'Sync Speedtest Tracker', subtitle: 'Pull latest results from port 5454', icon: <ChartBar size={15} />, run: () => onQuickAction('refresh_speedtest') },
      { id: 'act-backup', group: 'Actions', title: 'Export settings backup (JSON)', subtitle: 'Save device names, rules, and targets', icon: <DownloadSimple size={15} />, run: () => onQuickAction('export_backup') },
    ]

    for (const d of devices) {
      items.push({
        id: `dev-${d.id}`,
        group: 'Devices',
        title: deviceDisplayName(d),
        subtitle: `${d.ip}${d.mac ? ` · ${d.mac}` : ''}${d.tag ? ` · ${d.tag}` : ''}`,
        icon: <Devices size={15} />,
        run: () => onOpenDevice(d.id),
      })
    }

    for (const c of containers) {
      items.push({
        id: `ctr-${c.id}`,
        group: 'Containers',
        title: c.name,
        subtitle: `${c.state} · View last 100 logs`,
        icon: <HardDrives size={15} />,
        run: () => onOpenContainerLogs(c),
      })
    }

    const seenDomains = new Set<string>()
    for (const ad of activeDevices) {
      for (const dm of ad.recent_domains || []) {
        if (!dm.domain || seenDomains.has(dm.domain)) continue
        seenDomains.add(dm.domain)
        items.push({
          id: `dom-${dm.domain}`,
          group: 'Domains',
          title: dm.domain,
          subtitle: `${dm.service_name} · ${dm.category}`,
          icon: <Globe size={15} />,
          run: () => onSearchActivity(dm.domain),
        })
      }
    }

    return items
  }, [devices, containers, activeDevices, onNavigate, onOpenDevice, onOpenContainerLogs, onSearchActivity, onQuickAction])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return allItems.slice(0, 14)
    return allItems
      .filter((it) => `${it.title} ${it.subtitle} ${it.group}`.toLowerCase().includes(q))
      .slice(0, 20)
  }, [allItems, query])

  useEffect(() => {
    setIdx(0)
  }, [query])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      } else if (e.key === 'ArrowDown') {
        e.preventDefault()
        setIdx((i) => Math.min(filtered.length - 1, i + 1))
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setIdx((i) => Math.max(0, i - 1))
      } else if (e.key === 'Enter' && filtered[idx]) {
        e.preventDefault()
        filtered[idx].run()
        onClose()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, filtered, idx, onClose])

  if (!open) return null

  return (
    <div className="fixed inset-0 z-[90] flex items-start justify-center pt-[12vh] px-4" role="dialog" aria-modal="true" aria-label="Command palette">
      <div className="fixed inset-0 bg-black/70" onClick={onClose} aria-hidden="true" />
      <div className="relative z-10 w-full max-w-xl rounded-[14px] border border-[rgba(237,237,237,0.12)] bg-[#19191b] shadow-2xl overflow-hidden">
        <div className="flex items-center gap-2.5 border-b border-[rgba(237,237,237,0.08)] px-4 h-12">
          <MagnifyingGlass size={16} className="text-[#85858b] shrink-0" aria-hidden="true" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to device, domain, container, or action"
            className="flex-1 bg-transparent text-[14px] text-[#ededed] placeholder-[#85858b] focus:outline-none"
          />
          <kbd className="rounded bg-[#232325] border border-[rgba(237,237,237,0.1)] px-1.5 py-0.5 text-[11px] text-[#85858b]">
            Esc
          </kbd>
        </div>

        <div className="max-h-[56vh] overflow-y-auto py-2">
          {filtered.length === 0 ? (
            <div className="px-4 py-10 text-center text-[13px] text-[#85858b]">
              No matches for "{query}"
            </div>
          ) : (
            filtered.map((item, i) => (
              <button
                key={item.id}
                type="button"
                onMouseEnter={() => setIdx(i)}
                onClick={() => {
                  item.run()
                  onClose()
                }}
                className={`w-full flex items-center justify-between gap-3 px-4 py-2.5 text-left transition-colors cursor-pointer ${
                  i === idx ? 'bg-[#232325] text-[#ededed]' : 'text-[#a1a1a6]'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span className="text-[#85858b] shrink-0">{item.icon}</span>
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-[#ededed] truncate">{item.title}</div>
                    <div className="text-[12px] text-[#85858b] truncate tabular-nums">{item.subtitle}</div>
                  </div>
                </div>
                <span className="text-[11px] text-[#85858b] shrink-0">{item.group}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  )
}
