import React, { useCallback, useEffect, useState } from 'react'
import { ArrowSquareOut, ArrowsClockwise } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type { SpeedtestResponse, SpeedtestResult } from '../types'
import { formatDateTime, formatRelativeTime } from '../lib/format'

interface SpeedtestPanelProps {
  compact?: boolean
  initialLatest?: SpeedtestResult | null
  capacityMbps?: number
}

export function SpeedtestPanel({ compact = false, initialLatest = null, capacityMbps = 200 }: SpeedtestPanelProps) {
  const [data, setData] = useState<SpeedtestResponse | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const res = await apiFetch<SpeedtestResponse>(`/api/speedtest?limit=${compact ? 10 : 30}`)
      setData(res)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Speedtest Tracker unavailable')
    }
  }, [compact])

  useEffect(() => {
    load()
  }, [load])

  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      const res = await apiFetch<SpeedtestResponse>('/api/speedtest/refresh', { method: 'POST' })
      setData(res)
      setError('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Refresh failed')
    } finally {
      setRefreshing(false)
    }
  }

  const latest = data?.latest || initialLatest
  const cap = data?.capacity_mbps || capacityMbps || 200
  const results = data?.results || (latest ? [latest] : [])

  const dlPct = latest ? Math.min(100, (latest.download_mbps / cap) * 100) : 0
  const ulPct = latest ? Math.min(100, (latest.upload_mbps / cap) * 100) : 0
  const maxBarMbps = Math.max(cap, ...results.map((r) => Math.max(r.download_mbps, r.upload_mbps)), 100)

  if (compact) {
    return (
      <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <div>
              <div className="text-[12px] text-[#85858b]">Last speedtest</div>
              <div className="text-[13px] font-medium text-[#ededed] tabular-nums mt-0.5">
                {latest ? `${latest.server_name || 'Speedtest'} · ${formatRelativeTime(latest.ts)}` : 'Waiting for data'}
              </div>
            </div>

            {latest && (
              <>
                <div className="tabular-nums">
                  <div className="text-[11px] text-[#85858b]">Download vs {cap} Mbps</div>
                  <div className="flex items-center gap-2 mt-0.5">
                    <span className="text-[15px] font-medium text-[#4cc38a]">
                      {latest.download_mbps.toFixed(1)} Mbps
                    </span>
                    <span className="text-[11px] text-[#85858b]">
                      ({dlPct.toFixed(0)}%{latest.download_mbps > cap ? ' · burst' : ''})
                    </span>
                  </div>
                </div>
                <div className="tabular-nums">
                  <div className="text-[11px] text-[#85858b]">Upload</div>
                  <div className="flex items-center gap-2 mt-0.5">
                    <span className="text-[15px] font-medium text-[#52a8ff]">
                      {latest.upload_mbps.toFixed(1)} Mbps
                    </span>
                    <span className="text-[11px] text-[#85858b]">({ulPct.toFixed(0)}%)</span>
                  </div>
                </div>
                <div className="tabular-nums">
                  <div className="text-[11px] text-[#85858b]">Ping</div>
                  <div className="text-[15px] font-medium text-[#ededed] mt-0.5">
                    {latest.ping_ms.toFixed(1)} ms
                  </div>
                </div>
              </>
            )}
          </div>

          <div className="flex items-center gap-2">
            {latest?.result_url && (
              <a
                href={latest.result_url}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12px]"
              >
                <span>Result</span>
                <ArrowSquareOut size={12} aria-hidden="true" />
              </a>
            )}
            <button
              type="button"
              onClick={handleRefresh}
              disabled={refreshing}
              className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12px] cursor-pointer disabled:opacity-60"
            >
              <ArrowsClockwise size={13} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
              <span>Sync</span>
            </button>
          </div>
        </div>
        {error && <div className="mt-2 text-[12px] text-[#e5a93c]">{error}</div>}
      </section>
    )
  }

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-[rgba(237,237,237,0.08)]">
        <div>
          <h2 className="text-[15px] font-medium text-[#ededed]">Speedtest Tracker history</h2>
          <p className="text-[12px] text-[#85858b] mt-0.5">
            Compared against your {cap} Mbps plan · {data?.status?.message || 'Port 5454'}
          </p>
        </div>
        <button
          type="button"
          onClick={handleRefresh}
          disabled={refreshing}
          className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] cursor-pointer disabled:opacity-60"
        >
          <ArrowsClockwise size={13} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
          <span>{refreshing ? 'Syncing' : 'Sync now'}</span>
        </button>
      </div>

      {error && (
        <div className="px-5 py-3 text-[12px] text-[#e5a93c] border-b border-[rgba(237,237,237,0.06)]">
          {error}
        </div>
      )}

      {results.length === 0 ? (
        <div className="px-5 py-10 text-center text-[13px] text-[#85858b]">
          No speedtest results synced yet. Add an API token in Events and settings for full multi-run history.
        </div>
      ) : (
        <div className="p-5 space-y-5">
          {/* Compact bar chart comparing Download/Upload to plan baseline */}
          {results.length >= 2 && (
            <div className="relative h-28 flex items-end gap-1.5 border-b border-[rgba(237,237,237,0.08)] pb-1">
              <div
                className="pointer-events-none absolute inset-x-0 border-t border-dashed border-[#e5a93c]/45"
                style={{ bottom: `${Math.min(96, (cap / maxBarMbps) * 100)}%` }}
              >
                <span className="absolute right-0 -top-4 text-[10px] text-[#e5a93c] tabular-nums">
                  {cap} Mbps plan
                </span>
              </div>
              {results
                .slice()
                .reverse()
                .map((r) => {
                  const dh = Math.max(2, (r.download_mbps / maxBarMbps) * 100)
                  const uh = Math.max(2, (r.upload_mbps / maxBarMbps) * 100)
                  return (
                    <div
                      key={r.id}
                      title={`${formatDateTime(r.ts)} · ↓ ${r.download_mbps} Mbps · ↑ ${r.upload_mbps} Mbps · ${r.ping_ms} ms`}
                      className="flex-1 h-full flex items-end justify-center gap-0.5 min-w-[6px]"
                    >
                      <div
                        className="w-1/2 max-w-[10px] rounded-t-[2px] bg-[#4cc38a]/85"
                        style={{ height: `${dh}%` }}
                      />
                      <div
                        className="w-1/2 max-w-[10px] rounded-t-[2px] bg-[#52a8ff]/85"
                        style={{ height: `${uh}%` }}
                      />
                    </div>
                  )
                })}
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead className="text-[12px] text-[#85858b] border-b border-[rgba(237,237,237,0.06)]">
                <tr>
                  <th className="pb-2 font-normal">Time</th>
                  <th className="pb-2 font-normal">Server</th>
                  <th className="pb-2 font-normal text-right">Download</th>
                  <th className="pb-2 font-normal text-right">Upload</th>
                  <th className="pb-2 font-normal text-right">Ping</th>
                  <th className="pb-2 font-normal text-right">Link</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[rgba(237,237,237,0.06)] tabular-nums">
                {results.slice(0, 12).map((r) => (
                  <tr key={r.id}>
                    <td className="py-2.5 text-[#a1a1a6] whitespace-nowrap">{formatDateTime(r.ts)}</td>
                    <td className="py-2.5 text-[#ededed]">{r.server_name || r.server_host || '—'}</td>
                    <td className="py-2.5 text-right text-[#4cc38a] font-medium whitespace-nowrap">
                      {r.download_mbps.toFixed(1)} Mbps
                    </td>
                    <td className="py-2.5 text-right text-[#52a8ff] font-medium whitespace-nowrap">
                      {r.upload_mbps.toFixed(1)} Mbps
                    </td>
                    <td className="py-2.5 text-right text-[#ededed] whitespace-nowrap">
                      {r.ping_ms.toFixed(1)} ms
                    </td>
                    <td className="py-2.5 text-right whitespace-nowrap">
                      {r.result_url ? (
                        <a
                          href={r.result_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 text-[12px] text-[#a1a1a6] hover:text-[#52a8ff]"
                        >
                          View
                          <ArrowSquareOut size={12} aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="text-[#85858b]">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  )
}
