import React, { useMemo, useState } from 'react'
import {
  ArrowRight,
  ArrowSquareOut,
  CaretDown,
  CaretRight,
  Cpu,
  Desktop,
  DeviceMobile,
  HardDrives,
  Laptop,
  MagnifyingGlass,
  WifiHigh,
} from '@phosphor-icons/react'
import type { DeviceActiveServices } from '../types'
import { formatClock, formatRelativeTime, formatSpeed } from '../lib/format'

const WINDOWS = [
  { label: '2m', value: 120 },
  { label: '5m', value: 300 },
  { label: '15m', value: 900 },
  { label: '1h', value: 3600 },
]

function DeviceGlyph({ icon }: { icon: string }) {
  const props = { size: 15, className: 'text-[#85858b]', 'aria-hidden': true as const }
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

interface ActiveByDevicePanelProps {
  devices: DeviceActiveServices[]
  loading: boolean
  windowSec?: number
  onWindowChange?: (w: number) => void
  includeBackground?: boolean
  onToggleBackground?: (v: boolean) => void
  compact?: boolean
  onViewAll?: () => void
  onSelectDevice?: (deviceNameOrIp: string) => void
  onSelectService?: (serviceName: string) => void
}

export function ActiveByDevicePanel({
  devices,
  loading,
  windowSec = 300,
  onWindowChange,
  includeBackground = false,
  onToggleBackground,
  compact = false,
  onViewAll,
  onSelectDevice,
  onSelectService,
}: ActiveByDevicePanelProps) {
  const [search, setSearch] = useState('')
  const [expandedIps, setExpandedIps] = useState<Set<string>>(() => new Set())

  const toggleExpand = (ip: string) => {
    setExpandedIps((prev) => {
      const next = new Set(prev)
      if (next.has(ip)) next.delete(ip)
      else next.add(ip)
      return next
    })
  }

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase()
    const filtered = devices.filter((d) => {
      if (!q) return true
      const svcText = d.services.map((s) => `${s.service_name} ${s.category} ${s.top_domain || ''}`).join(' ')
      const domText = (d.recent_domains || []).map((dm) => dm.domain).join(' ')
      return `${d.device_name} ${d.client_ip} ${d.tag} ${d.last_domain || ''} ${svcText} ${domText}`
        .toLowerCase()
        .includes(q)
    })
    return compact ? filtered.slice(0, 8) : filtered
  }, [devices, search, compact])

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
        <div>
          <h2 className="text-[15px] font-medium text-[#ededed]">
            {compact ? 'Active services and domains by device' : 'What each device is accessing now'}
          </h2>
          <p className="text-[12px] text-[#85858b] mt-0.5">
            Exact hostnames from DNS. HTTPS paths after the domain are encrypted
          </p>
        </div>

        {compact ? (
          onViewAll && (
            <button
              type="button"
              onClick={onViewAll}
              className="btn-secondary shrink-0 inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium cursor-pointer"
            >
              View all
              <ArrowRight size={13} aria-hidden="true" />
            </button>
          )
        ) : (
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
                placeholder="Filter device, app, or domain"
                aria-label="Filter active devices, services, or domains"
                className="h-8 w-48 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>

            {onToggleBackground && (
              <label className="inline-flex h-8 items-center gap-2 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#a1a1a6] cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeBackground}
                  onChange={(e) => onToggleBackground(e.target.checked)}
                  className="rounded border-[rgba(237,237,237,0.2)]"
                />
                Background
              </label>
            )}

            {onWindowChange && (
              <div
                className="inline-flex h-8 items-center rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
                role="tablist"
                aria-label="Activity time window"
              >
                {WINDOWS.map((w) => (
                  <button
                    key={w.value}
                    type="button"
                    role="tab"
                    aria-selected={windowSec === w.value}
                    onClick={() => onWindowChange(w.value)}
                    className={`h-full rounded-[6px] px-2 text-[12px] tabular-nums transition-colors cursor-pointer ${
                      windowSec === w.value
                        ? 'surface-active text-[#ededed] font-medium'
                        : 'text-[#85858b] hover:text-[#ededed]'
                    }`}
                  >
                    {w.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {loading && devices.length === 0 ? (
        <div className="p-5 space-y-2.5">
          {Array.from({ length: compact ? 3 : 4 }).map((_, i) => (
            <div key={i} className="h-14 skeleton" />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
          No active device traffic recorded in this time window
        </div>
      ) : (
        <div className="divide-y divide-[rgba(237,237,237,0.06)]">
          {visible.map((d) => {
            const showSubIp = Boolean(d.device_name && d.device_name !== d.client_ip)
            const hasSpeed = d.down_bps > 1000 || d.up_bps > 1000
            const isExpanded = expandedIps.has(d.client_ip)
            const recentDomains = d.recent_domains || []

            return (
              <div key={d.client_ip} className="transition-colors">
                <div className="flex flex-col md:flex-row md:items-start gap-3 px-5 py-3.5 hover:bg-[#232325]/45 transition-colors">
                  {/* Device column */}
                  <div className="flex items-center gap-2.5 md:w-60 shrink-0 min-w-0">
                    {recentDomains.length > 0 ? (
                      <button
                        type="button"
                        onClick={() => toggleExpand(d.client_ip)}
                        aria-expanded={isExpanded}
                        aria-label={isExpanded ? `Collapse domains for ${d.device_name}` : `Expand domains for ${d.device_name}`}
                        className="rounded p-1 text-[#85858b] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer shrink-0"
                      >
                        {isExpanded ? <CaretDown size={13} aria-hidden="true" /> : <CaretRight size={13} aria-hidden="true" />}
                      </button>
                    ) : (
                      <span className="w-[21px] shrink-0" />
                    )}
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415]">
                      <DeviceGlyph icon={d.icon} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                            d.is_live ? 'bg-[#4cc38a]' : 'bg-[#85858b]'
                          }`}
                          aria-hidden="true"
                        />
                        {onSelectDevice ? (
                          <button
                            type="button"
                            onClick={() => onSelectDevice(d.client_ip)}
                            className="text-[13px] font-medium text-[#ededed] hover:text-white hover:underline truncate cursor-pointer text-left"
                          >
                            {d.device_name}
                          </button>
                        ) : (
                          <span className="text-[13px] font-medium text-[#ededed] truncate">
                            {d.device_name}
                          </span>
                        )}
                      </div>
                      <div className="text-[12px] text-[#85858b] pl-3.5 truncate tabular-nums">
                        {showSubIp ? `${d.client_ip} · ${d.tag}` : d.tag}
                      </div>
                    </div>
                  </div>

                  {/* Exact last accessed domain + active service badges */}
                  <div className="flex-1 min-w-0 space-y-2">
                    {d.last_domain && (
                      <div className="flex flex-wrap items-center gap-2 text-[12px]">
                        <span className="text-[#85858b]">
                          {d.is_live ? 'Accessing now' : 'Last accessed'}
                        </span>
                        <a
                          href={`https://${d.last_domain}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 rounded-[6px] border border-[rgba(237,237,237,0.12)] bg-[#141415] px-2 py-0.5 font-medium text-[#ededed] hover:border-[#52a8ff]/50 hover:text-[#52a8ff] transition-colors truncate max-w-full"
                          title={`Open https://${d.last_domain}`}
                        >
                          <span className="truncate">{d.last_domain}</span>
                          <ArrowSquareOut size={12} className="shrink-0 text-[#85858b]" aria-hidden="true" />
                        </a>
                        {d.last_domain_ts ? (
                          <span className="text-[#85858b] tabular-nums">
                            {formatRelativeTime(d.last_domain_ts)}
                          </span>
                        ) : null}
                      </div>
                    )}

                    <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                      {d.services.length === 0 ? (
                        <span className="text-[12px] text-[#85858b]">Background or blocked traffic only</span>
                      ) : (
                        d.services.map((s) => {
                          const cls = s.is_live && !s.background
                            ? 'border-[#4cc38a]/30 bg-[#4cc38a]/10 text-[#ededed]'
                            : 'border-[rgba(237,237,237,0.08)] bg-[#141415] text-[#a1a1a6]'
                          const title = s.top_domain
                            ? `${s.service_name} · ${s.top_domain} (${s.hits} hits, ${formatRelativeTime(s.last_ts)})`
                            : `${s.service_name} (${s.category}) · ${s.hits} hits`

                          const inner = (
                            <>
                              <span
                                className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                  s.is_live && !s.background
                                    ? 'bg-[#4cc38a]'
                                    : s.is_live
                                      ? 'bg-[#a1a1a6]'
                                      : 'bg-[#525257]'
                                }`}
                                aria-hidden="true"
                              />
                              <span className="font-medium">{s.service_name}</span>
                              {!compact && (
                                <span className="text-[#85858b] tabular-nums">{s.hits}</span>
                              )}
                            </>
                          )

                          return onSelectService ? (
                            <button
                              key={`${s.service_name}-${s.category}`}
                              type="button"
                              title={title}
                              onClick={() => onSelectService(s.service_name)}
                              className={`inline-flex items-center gap-1.5 rounded-[6px] border px-2 py-0.5 text-[12px] hover:border-[rgba(237,237,237,0.2)] transition-colors cursor-pointer ${cls}`}
                            >
                              {inner}
                            </button>
                          ) : (
                            <span
                              key={`${s.service_name}-${s.category}`}
                              title={title}
                              className={`inline-flex items-center gap-1.5 rounded-[6px] border px-2 py-0.5 text-[12px] ${cls}`}
                            >
                              {inner}
                            </span>
                          )
                        })
                      )}
                      {recentDomains.length > 1 && (
                        <button
                          type="button"
                          onClick={() => toggleExpand(d.client_ip)}
                          className="text-[12px] text-[#85858b] hover:text-[#ededed] px-1.5 py-0.5 transition-colors cursor-pointer tabular-nums"
                        >
                          {isExpanded ? 'Hide domains' : `${recentDomains.length} domains`}
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Live speed & blocked summary */}
                  <div className="md:text-right shrink-0 flex md:flex-col items-center md:items-end justify-between gap-1 text-[12px] tabular-nums">
                    <div className="text-[#a1a1a6]">
                      {hasSpeed ? (
                        <>
                          {d.down_bps > 1000 && (
                            <span className="text-[#4cc38a]">↓ {formatSpeed(d.down_bps)}</span>
                          )}
                          {d.down_bps > 1000 && d.up_bps > 1000 && (
                            <span className="text-[#525257] mx-1.5">·</span>
                          )}
                          {d.up_bps > 1000 && (
                            <span className="text-[#52a8ff]">↑ {formatSpeed(d.up_bps)}</span>
                          )}
                        </>
                      ) : (
                        <span className={d.is_live ? 'text-[#4cc38a]' : 'text-[#85858b]'}>
                          {d.is_live ? 'Active now' : formatRelativeTime(d.last_ts)}
                        </span>
                      )}
                    </div>
                    <div className="text-[#85858b]">
                      {d.total_hits} queries
                      {d.blocked_hits > 0 ? ` · ${d.blocked_hits} blocked` : ''}
                    </div>
                  </div>
                </div>

                {/* Expandable exact domain timeline */}
                {isExpanded && recentDomains.length > 0 && (
                  <div className="bg-[#141415]/80 border-t border-[rgba(237,237,237,0.06)] px-5 py-2.5 md:pl-[4.75rem]">
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-[12px]">
                        <thead className="text-[#85858b]">
                          <tr>
                            <th className="py-1.5 pr-4 font-normal">Domain</th>
                            <th className="py-1.5 pr-4 font-normal">Service</th>
                            <th className="py-1.5 pr-4 font-normal text-right">Hits</th>
                            <th className="py-1.5 font-normal text-right">Time</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-[rgba(237,237,237,0.05)]">
                          {recentDomains.map((dm) => (
                            <tr key={`${dm.domain}-${dm.service_name}`}>
                              <td className="py-1.5 pr-4">
                                <div className="flex items-center gap-2">
                                  <span
                                    className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                                      dm.is_live ? 'bg-[#4cc38a]' : 'bg-[#525257]'
                                    }`}
                                    aria-hidden="true"
                                  />
                                  <a
                                    href={`https://${dm.domain}`}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1 text-[#ededed] hover:text-[#52a8ff] transition-colors truncate max-w-md"
                                  >
                                    <span className="truncate">{dm.domain}</span>
                                    <ArrowSquareOut size={11} className="shrink-0 text-[#85858b]" aria-hidden="true" />
                                  </a>
                                </div>
                              </td>
                              <td className="py-1.5 pr-4 text-[#a1a1a6] whitespace-nowrap">{dm.service_name}</td>
                              <td className="py-1.5 pr-4 text-right text-[#a1a1a6] tabular-nums whitespace-nowrap">{dm.hits}</td>
                              <td className="py-1.5 text-right text-[#85858b] tabular-nums whitespace-nowrap">
                                {formatClock(dm.last_ts)} · {formatRelativeTime(dm.last_ts)}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
