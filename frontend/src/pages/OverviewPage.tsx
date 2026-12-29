import React, { useMemo, useState } from 'react'
import { ArrowRight, MagnifyingGlass, WarningCircle } from '@phosphor-icons/react'
import type { BandwidthResponse, ContainerInfo, DeviceActiveServices, OverviewData, TabId, TelemetryResponse } from '../types'
import { LatencyChart } from '../components/LatencyChart'
import { SpeedMonitor } from '../components/SpeedMonitor'
import { ActiveByDevicePanel } from '../components/ActiveByDevicePanel'
import { IspBanner } from '../components/IspBanner'
import { HostVitalsStrip } from '../components/HostVitalsStrip'
import { SpeedtestPanel } from '../components/SpeedtestPanel'
import { formatMb, formatMs } from '../lib/format'

interface OverviewPageProps {
  overview: OverviewData | null
  livePaused: boolean
  onRefreshIsp: () => Promise<void>
  bandwidth: BandwidthResponse | null
  bandwidthRange: string
  onBandwidthRangeChange: (r: string) => void
  bandwidthLoading: boolean
  activeDevices: DeviceActiveServices[]
  activeDevicesLoading: boolean
  telemetry: TelemetryResponse | null
  telemetryRange: string
  onRangeChange: (r: string) => void
  telemetryLoading: boolean
  containers: ContainerInfo[]
  dockerAvailable: boolean
  dockerError: string
  onNavigate: (tab: TabId) => void
  onOpenContainerLogs: (container: ContainerInfo) => void
}

export function OverviewPage({
  overview,
  livePaused,
  onRefreshIsp,
  bandwidth,
  bandwidthRange,
  onBandwidthRangeChange,
  bandwidthLoading,
  activeDevices,
  activeDevicesLoading,
  telemetry,
  telemetryRange,
  onRangeChange,
  telemetryLoading,
  containers,
  dockerAvailable,
  dockerError,
  onNavigate,
  onOpenContainerLogs,
}: OverviewPageProps) {
  const [containerFilter, setContainerFilter] = useState<'all' | 'running' | 'issues'>('all')
  const [containerSearch, setContainerSearch] = useState('')

  const gw = overview?.targets.find((t) => t.role === 'gateway')
  const isp = overview?.targets.find((t) => t.role === 'isp')
  const adguardState = overview?.adguard.state

  const filteredContainers = useMemo(() => {
    const q = containerSearch.trim().toLowerCase()
    return containers.filter((c) => {
      if (containerFilter === 'running' && c.state !== 'running') return false
      if (containerFilter === 'issues' && c.state === 'running') return false
      if (q && !c.name.toLowerCase().includes(q) && !c.image.toLowerCase().includes(q)) return false
      return true
    })
  }, [containers, containerFilter, containerSearch])

  const maxMemMb = useMemo(() => {
    return Math.max(128, ...containers.map((c) => c.mem_mb || 0))
  }, [containers])

  return (
    <div className="space-y-6">
      {adguardState === 'auth_required' && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-[#e5a93c]/30 bg-[#e5a93c]/8 px-4 py-3 text-[13px]">
          <div className="flex items-start gap-2.5 text-[#ededed]">
            <WarningCircle size={16} className="shrink-0 mt-0.5 text-[#e5a93c]" aria-hidden="true" />
            <span>
              AdGuard Home requires authentication. Add credentials to stream DNS activity and block rates
            </span>
          </div>
          <button
            type="button"
            onClick={() => onNavigate('settings')}
            className="btn-secondary shrink-0 inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium cursor-pointer"
          >
            Configure
            <ArrowRight size={13} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* ISP name, assigned IP & session duration */}
      <IspBanner isp={overview?.isp} livePaused={livePaused} onRefresh={onRefreshIsp} />

      {/* HP 250 G4 host vitals strip */}
      <HostVitalsStrip vitals={overview?.host} />

      {/* Row 1: Four numbers-only stat cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Gateway latency</div>
          {!overview ? (
            <div className="mt-3 h-8 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium font-mono-data text-[#ededed]">
                {formatMs(gw?.latency_ms)}
              </div>
              <div className="mt-2.5 text-[12px] font-mono-data text-[#85858b]">
                ISP {formatMs(isp?.latency_ms)} · {gw?.packet_loss_pct ?? 0}% loss
              </div>
            </>
          )}
        </div>

        <button
          type="button"
          onClick={() => onNavigate('devices')}
          className="text-left rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5 hover:border-[rgba(237,237,237,0.16)] transition-colors cursor-pointer"
        >
          <div className="text-[13px] text-[#a1a1a6]">Active devices</div>
          {!overview ? (
            <div className="mt-3 h-8 w-16 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium font-mono-data text-[#ededed]">
                {overview.devices.online}
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b]">
                {overview.devices.unknown > 0 ? (
                  <span className="text-[#e5a93c]">{overview.devices.unknown} unknown flagged</span>
                ) : (overview.dns_bypass_count || 0) > 0 ? (
                  <span className="text-[#e5a93c]">{overview.dns_bypass_count} possible DNS bypass</span>
                ) : (
                  `of ${overview.devices.total} discovered on LAN`
                )}
              </div>
            </>
          )}
        </button>

        <button
          type="button"
          onClick={() => onNavigate('activity')}
          className="text-left rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5 hover:border-[rgba(237,237,237,0.16)] transition-colors cursor-pointer"
        >
          <div className="text-[13px] text-[#a1a1a6]">DNS blocked</div>
          {!overview ? (
            <div className="mt-3 h-8 w-20 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium font-mono-data text-[#ededed]">
                {overview.dns.blocked_pct.toFixed(1)}%
              </div>
              <div className="mt-2.5 text-[12px] font-mono-data text-[#85858b]">
                {overview.dns.blocked.toLocaleString()} of {overview.dns.queries.toLocaleString()} queries
              </div>
            </>
          )}
        </button>

        <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
          <div className="text-[13px] text-[#a1a1a6]">Containers</div>
          {!overview ? (
            <div className="mt-3 h-8 w-20 skeleton" />
          ) : (
            <>
              <div className="mt-2 text-[28px] leading-none font-medium font-mono-data text-[#ededed]">
                {overview.docker.running}
                <span className="text-[16px] text-[#85858b]"> / {overview.docker.total}</span>
              </div>
              <div className="mt-2.5 text-[12px] text-[#85858b]">
                {!overview.docker.available ? (
                  <span className="text-[#e5484d]">Socket unavailable</span>
                ) : overview.docker.issues > 0 ? (
                  <span className="text-[#e5a93c]">{overview.docker.issues} stopped or restarting</span>
                ) : (
                  'All monitored services running'
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {/* Live Speed & Bandwidth Monitor */}
      <SpeedMonitor
        data={bandwidth}
        range={bandwidthRange}
        onRangeChange={onBandwidthRangeChange}
        loading={bandwidthLoading}
        onNavigate={onNavigate}
      />

      {/* Latest Speedtest Tracker run vs plan */}
      <SpeedtestPanel
        compact
        initialLatest={overview?.speedtest}
        capacityMbps={bandwidth?.network.capacity_mbps || 200}
      />

      {/* What each device is using right now */}
      <ActiveByDevicePanel
        devices={activeDevices}
        loading={activeDevicesLoading}
        compact
        onViewAll={() => onNavigate('activity')}
      />

      {/* Row 2: Asymmetric 8/4 split — wide chart beside narrow probe list */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
        <div className="lg:col-span-8">
          <LatencyChart
            targets={telemetry?.targets || []}
            series={telemetry?.series || {}}
            range={telemetryRange}
            onRangeChange={onRangeChange}
            loading={telemetryLoading}
          />
        </div>

        <section className="lg:col-span-4 rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5 flex flex-col">
          <div className="mb-4 flex items-start justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-medium text-[#ededed]">Probe targets</h2>
              <p className="text-[12px] text-[#85858b] mt-0.5">
                {bandwidth?.network.capacity_mbps || 200} Mbps · {overview?.isp?.isp_name || 'WAN'} baseline
              </p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate('settings')}
              className="text-[12px] text-[#85858b] hover:text-[#ededed] transition-colors cursor-pointer"
            >
              Manage
            </button>
          </div>

          {!overview ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="h-12 skeleton" />
              ))}
            </div>
          ) : (
            <div className="divide-y divide-[rgba(237,237,237,0.06)] flex-1">
              {overview.targets.map((t) => {
                const up = t.is_up === 1
                const pending = t.is_up === null
                return (
                  <div key={t.target_id} className="flex items-center justify-between gap-3 py-3 first:pt-1 last:pb-0">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                            pending ? 'bg-[#85858b]' : up ? 'bg-[#4cc38a]' : 'bg-[#e5484d]'
                          }`}
                          aria-hidden="true"
                        />
                        <span className="text-[13px] font-medium text-[#ededed] truncate">{t.name}</span>
                      </div>
                      <div className="text-[12px] font-mono-data text-[#85858b] pl-3.5 truncate mt-0.5">
                        {t.target}
                      </div>
                    </div>
                    <div className="text-right font-mono-data shrink-0">
                      <div className="text-[13px] text-[#ededed]">{formatMs(t.latency_ms)}</div>
                      <div className="text-[12px] text-[#85858b]">
                        {t.uptime_7d_pct !== null && t.uptime_7d_pct !== undefined
                          ? `${t.uptime_7d_pct.toFixed(1)}% 7d`
                          : t.jitter_ms !== null && t.jitter_ms !== undefined
                            ? `±${t.jitter_ms.toFixed(1)}`
                            : '—'}{' '}
                        ·{' '}
                        {t.packet_loss_pct !== null && t.packet_loss_pct !== undefined
                          ? `${t.packet_loss_pct.toFixed(0)}% loss`
                          : '—'}
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </section>
      </div>

      {/* Row 3: Scannable filterable container table */}
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
          <div>
            <h2 className="text-[15px] font-medium text-[#ededed]">Containers</h2>
            <p className="text-[12px] text-[#85858b] mt-0.5">
              {dockerAvailable ? `${containers.length} monitored via read-only Docker socket` : dockerError}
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
                value={containerSearch}
                onChange={(e) => setContainerSearch(e.target.value)}
                placeholder="Filter containers"
                aria-label="Filter containers"
                className="h-8 w-44 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
              />
            </div>
            <div className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5">
              {([
                ['all', 'All'],
                ['running', 'Running'],
                ['issues', 'Issues'],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setContainerFilter(id)}
                  className={`rounded-[6px] px-2.5 py-1 text-[12px] transition-colors cursor-pointer ${
                    containerFilter === id
                      ? 'surface-active text-[#ededed]'
                      : 'text-[#85858b] hover:text-[#ededed]'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {!dockerAvailable ? (
          <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
            Docker socket unavailable: {dockerError || 'Check /var/run/docker.sock:ro mount'}
          </div>
        ) : filteredContainers.length === 0 ? (
          <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
            No containers match the current filter
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="bg-[#141415]/60 text-[12px] text-[#85858b]">
                <tr>
                  <th className="px-5 py-2.5 font-normal">Container</th>
                  <th className="px-5 py-2.5 font-normal">State</th>
                  <th className="px-5 py-2.5 font-normal">Uptime</th>
                  <th className="px-5 py-2.5 font-normal text-right">CPU</th>
                  <th className="px-5 py-2.5 font-normal text-right w-52">Memory</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[rgba(237,237,237,0.06)]">
                {filteredContainers.map((c) => {
                  const running = c.state === 'running'
                  const restarting = c.state === 'restarting'
                  const dot = running ? 'bg-[#4cc38a]' : restarting ? 'bg-[#e5a93c]' : 'bg-[#e5484d]'
                  const stateText = running ? 'text-[#a1a1a6]' : restarting ? 'text-[#e5a93c]' : 'text-[#e5484d]'
                  const memPct = Math.min(100, (c.mem_mb / maxMemMb) * 100)

                  return (
                    <tr
                      key={c.id}
                      onClick={() => onOpenContainerLogs(c)}
                      title="Click to view recent logs"
                      className="hover:bg-[#232325]/60 transition-colors cursor-pointer"
                    >
                      <td className="px-5 py-2.5">
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-[#ededed]">{c.name}</span>
                          <span className="text-[11px] text-[#525257]">Logs</span>
                        </div>
                        <div className="text-[12px] font-mono-data text-[#85858b] truncate max-w-xs">{c.image}</div>
                      </td>
                      <td className="px-5 py-2.5">
                        <span className={`inline-flex items-center gap-2 capitalize ${stateText}`}>
                          <span className={`h-1.5 w-1.5 rounded-full ${dot}`} aria-hidden="true" />
                          {c.state}
                        </span>
                      </td>
                      <td className="px-5 py-2.5 text-[12px] font-mono-data text-[#a1a1a6] whitespace-nowrap">
                        {c.status}
                      </td>
                      <td className="px-5 py-2.5 text-right font-mono-data text-[#a1a1a6] whitespace-nowrap">
                        {running ? `${c.cpu_pct.toFixed(1)}%` : '—'}
                      </td>
                      <td className="px-5 py-2.5 text-right whitespace-nowrap">
                        {running ? (
                          <div className="inline-flex items-center justify-end gap-3 w-full">
                            <div className="hidden sm:block w-20 h-1 rounded-full bg-[#232325] overflow-hidden">
                              <div
                                className="h-full rounded-full bg-[#a1a1a6]"
                                style={{ width: `${Math.max(2, memPct)}%` }}
                              />
                            </div>
                            <span className="font-mono-data text-[#ededed] w-16 text-right">
                              {formatMb(c.mem_mb)}
                            </span>
                          </div>
                        ) : (
                          <span className="font-mono-data text-[#85858b]">—</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}
