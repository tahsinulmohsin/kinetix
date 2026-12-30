import React from 'react'
import { List, MagnifyingGlass, Pause, Play } from '@phosphor-icons/react'
import type { OverviewData, TabId } from '../types'
import { formatClock, formatMs, formatSpeed } from '../lib/format'

const TAB_TITLES: Record<TabId, string> = {
  overview: 'Overview',
  bandwidth: 'Bandwidth usage',
  activity: 'Active services',
  devices: 'Devices',
  blocking: 'Content blocking',
  settings: 'Events and settings',
}

interface TopBarProps {
  activeTab: TabId
  wsConnected: boolean
  livePaused: boolean
  onTogglePause: () => void
  lastUpdated: number | null
  overview: OverviewData | null
  liveSpeed?: { down_bps: number; up_bps: number } | null
  onOpenMobileNav: () => void
  onOpenCommandPalette?: () => void
}

export function TopBar({
  activeTab,
  wsConnected,
  livePaused,
  onTogglePause,
  lastUpdated,
  overview,
  liveSpeed,
  onOpenMobileNav,
  onOpenCommandPalette,
}: TopBarProps) {
  const gw = overview?.targets.find((t) => t.role === 'gateway')
  const isp = overview?.targets.find((t) => t.role === 'isp')

  const dotColor = overview?.network_down
    ? 'bg-[#e5484d]'
    : livePaused
      ? 'bg-[#e5a93c]'
      : wsConnected
        ? 'bg-[#4cc38a]'
        : 'bg-[#85858b]'

  const liveText = overview?.network_down
    ? overview.network_down_source === 'gateway'
      ? 'Gateway down'
      : 'ISP down'
    : livePaused
      ? 'Paused'
      : wsConnected
        ? 'Live'
        : 'Connecting'

  return (
    <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 bg-[#0f0f10] border-b border-[rgba(237,237,237,0.08)] px-4 lg:px-8">
      <div className="flex items-center gap-3 min-w-0">
        <button
          type="button"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          className="lg:hidden rounded-lg p-1.5 text-[#a1a1a6] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer"
        >
          <List size={18} aria-hidden="true" />
        </button>
        <h1 className="text-[15px] font-medium text-[#ededed] truncate">
          {TAB_TITLES[activeTab]}
        </h1>

        {overview && (
          <div className="hidden md:flex items-center gap-2 ml-2 pl-4 border-l border-[rgba(237,237,237,0.08)] text-[12px] font-mono-data text-[#85858b]">
            {liveSpeed && (
              <span className="hidden xl:inline-flex items-center gap-2 rounded bg-[#19191b] border border-[rgba(237,237,237,0.08)] px-1.5 py-0.5 text-[#a1a1a6]">
                <span className="text-[#4cc38a]">↓ {formatSpeed(liveSpeed.down_bps)}</span>
                <span className="text-[#52a8ff]">↑ {formatSpeed(liveSpeed.up_bps)}</span>
              </span>
            )}
            <span className="rounded bg-[#19191b] border border-[rgba(237,237,237,0.08)] px-1.5 py-0.5 text-[#a1a1a6]">
              GW <span className="text-[#ededed]">{formatMs(gw?.latency_ms)}</span>
            </span>
            <span className="rounded bg-[#19191b] border border-[rgba(237,237,237,0.08)] px-1.5 py-0.5 text-[#a1a1a6]">
              ISP <span className="text-[#ededed]">{formatMs(isp?.latency_ms)}</span>
            </span>
          </div>
        )}
      </div>

      <div className="flex items-center gap-2.5 shrink-0">
        {onOpenCommandPalette && (
          <button
            type="button"
            onClick={onOpenCommandPalette}
            aria-label="Open quick search"
            className="hidden sm:inline-flex h-8 items-center gap-2 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#85858b] hover:text-[#ededed] hover:border-[rgba(237,237,237,0.18)] transition-colors cursor-pointer"
          >
            <MagnifyingGlass size={13} aria-hidden="true" />
            <span>Search</span>
            <kbd className="rounded bg-[#232325] px-1 py-0.5 text-[10px] text-[#a1a1a6]">⌘K</kbd>
          </button>
        )}
        <span
          className="hidden sm:inline-flex items-center gap-2 text-[12px] font-mono-data text-[#85858b]"
          role="status"
          aria-atomic="true"
        >
          <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} aria-hidden="true" />
          <span className={overview?.network_down ? 'text-[#e5484d]' : 'text-[#a1a1a6]'}>{liveText}</span>
          <span className="text-[#525257]">{formatClock(lastUpdated)}</span>
        </span>

        <button
          type="button"
          onClick={onTogglePause}
          aria-pressed={livePaused}
          className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-3 text-[12px] font-medium cursor-pointer"
        >
          {livePaused ? (
            <>
              <Play size={12} weight="fill" aria-hidden="true" />
              <span>Resume</span>
            </>
          ) : (
            <>
              <Pause size={12} weight="fill" aria-hidden="true" />
              <span>Pause</span>
            </>
          )}
        </button>
      </div>
    </header>
  )
}
