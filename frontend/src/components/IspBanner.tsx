import React, { useEffect, useState } from 'react'
import { ArrowsClockwise, Check, Copy } from '@phosphor-icons/react'
import type { IspInfo } from '../types'
import { formatDateTime, formatDuration } from '../lib/format'

interface IspBannerProps {
  isp: IspInfo | undefined
  livePaused: boolean
  onRefresh: () => Promise<void>
}

export function IspBanner({ isp, livePaused, onRefresh }: IspBannerProps) {
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000))
  const [refreshing, setRefreshing] = useState(false)
  const [copiedIp, setCopiedIp] = useState(false)

  useEffect(() => {
    if (livePaused) return
    const id = setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000)
    return () => clearInterval(id)
  }, [livePaused])

  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      await onRefresh()
    } finally {
      setRefreshing(false)
    }
  }

  const handleCopy = (ip: string) => {
    navigator.clipboard.writeText(ip).catch(() => {})
    setCopiedIp(true)
    setTimeout(() => setCopiedIp(false), 1500)
  }

  const uptimeSec = isp?.connected_since
    ? Math.max(0, nowSec - isp.connected_since)
    : isp?.session_uptime_sec || 0

  const locationMeta = [isp?.asn, [isp?.city, isp?.country].filter(Boolean).join(', ')]
    .filter(Boolean)
    .join(' · ')

  const linkUp = Boolean(isp?.link_up)
  const wanTypeLabel = isp?.wan_type ? isp.wan_type.toUpperCase() : 'WAN'

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] overflow-hidden">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-12 divide-y sm:divide-y-0 sm:divide-x divide-[rgba(237,237,237,0.08)]">
        {/* Current ISP */}
        <div className="lg:col-span-3 px-5 py-4">
          <div className="text-[12px] text-[#85858b]">Current ISP</div>
          {!isp || (!isp.isp_name && !isp.error) ? (
            <div className="mt-2 h-6 w-28 skeleton" />
          ) : (
            <>
              <div className="mt-1.5 flex items-center gap-2">
                <span
                  className={`h-1.5 w-1.5 rounded-full shrink-0 ${
                    linkUp ? 'bg-[#4cc38a]' : 'bg-[#e5484d]'
                  }`}
                  aria-hidden="true"
                />
                <span className="text-[16px] font-medium text-[#ededed] truncate">
                  {isp.isp_name || 'Unknown ISP'}
                </span>
              </div>
              <div className="mt-1 text-[12px] text-[#85858b] truncate">
                {locationMeta || isp.error || 'Waiting for lookup'}
              </div>
            </>
          )}
        </div>

        {/* Assigned IP addresses */}
        <div className="lg:col-span-4 px-5 py-4">
          <div className="flex items-center gap-2 text-[12px] text-[#85858b]">
            <span>Public IP</span>
            {isp?.public_ip && isp?.wan_ip && (
              <span
                className={`rounded-[4px] px-1.5 py-0.5 text-[11px] font-medium ${
                  isp.is_cgnat
                    ? 'bg-[#e5a93c]/15 text-[#e5a93c]'
                    : 'bg-[#4cc38a]/12 text-[#4cc38a]'
                }`}
              >
                {isp.is_cgnat ? 'CGNAT' : 'Direct'}
              </span>
            )}
          </div>
          {!isp || (!isp.public_ip && !isp.error) ? (
            <div className="mt-2 h-6 w-32 skeleton" />
          ) : (
            <>
              <div className="mt-1.5 flex items-center gap-2">
                <span className="text-[16px] font-medium text-[#ededed] tabular-nums">
                  {isp.public_ip || 'Unavailable'}
                </span>
                {isp.public_ip && (
                  <button
                    type="button"
                    onClick={() => handleCopy(isp.public_ip)}
                    title="Copy public IP"
                    aria-label="Copy public IP"
                    className="rounded p-1 text-[#85858b] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer"
                  >
                    {copiedIp ? (
                      <Check size={13} className="text-[#4cc38a]" aria-hidden="true" />
                    ) : (
                      <Copy size={13} aria-hidden="true" />
                    )}
                  </button>
                )}
              </div>
              <div className="mt-1 text-[12px] text-[#85858b] tabular-nums truncate">
                {isp.wan_ip && isp.wan_ip !== isp.public_ip
                  ? `WAN ${isp.wan_ip} · ${wanTypeLabel}`
                  : isp.ipv6_addr
                    ? `IPv6 ${isp.ipv6_addr}`
                    : `${wanTypeLabel} connection`}
              </div>
            </>
          )}
        </div>

        {/* Connected duration */}
        <div className="lg:col-span-3 px-5 py-4">
          <div className="text-[12px] text-[#85858b]">Session duration</div>
          {!isp ? (
            <div className="mt-2 h-6 w-24 skeleton" />
          ) : (
            <>
              <div className="mt-1.5 text-[16px] font-medium text-[#ededed] tabular-nums">
                {formatDuration(uptimeSec)}
              </div>
              <div className="mt-1 text-[12px] text-[#85858b] tabular-nums truncate">
                {isp.connected_since
                  ? `Since ${formatDateTime(isp.connected_since)} · ${isp.uptime_source === 'router' ? `Router ${wanTypeLabel}` : 'Tracked'}`
                  : 'Waiting for session'}
              </div>
            </>
          )}
        </div>

        {/* Refresh action */}
        <div className="lg:col-span-2 px-5 py-4 flex lg:flex-col items-center lg:items-end justify-between gap-2">
          <span className="text-[12px] text-[#85858b] tabular-nums">
            {isp?.wan_ip && isp?.ipv6_addr && isp.wan_ip !== isp.public_ip ? 'Dual stack' : wanTypeLabel}
          </span>
          <button
            type="button"
            onClick={handleRefresh}
            disabled={refreshing}
            className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium disabled:opacity-60 cursor-pointer"
          >
            <ArrowsClockwise size={13} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
            {refreshing ? 'Checking' : 'Refresh'}
          </button>
        </div>
      </div>
    </section>
  )
}
