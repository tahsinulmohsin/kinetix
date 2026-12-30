import React from 'react'
import {
  Bell,
  ChartBar,
  Devices,
  Pulse,
  ShieldCheck,
  ShieldSlash,
  SignOut,
  X,
  type Icon as PhosphorIcon,
} from '@phosphor-icons/react'
import type { TabId } from '../types'
import { KinetixLogo } from './KinetixLogo'

interface SidebarProps {
  activeTab: TabId
  onSelect: (tab: TabId) => void
  unreadEvents: number
  unknownDevices: number
  username: string
  onLogout: () => void
  mobileOpen: boolean
  onCloseMobile: () => void
}

const NAV_ITEMS: Array<{ id: TabId; label: string; icon: PhosphorIcon }> = [
  { id: 'overview', label: 'Overview', icon: Pulse },
  { id: 'bandwidth', label: 'Bandwidth usage', icon: ChartBar },
  { id: 'activity', label: 'Active services', icon: ShieldCheck },
  { id: 'devices', label: 'Devices', icon: Devices },
  { id: 'blocking', label: 'Content blocking', icon: ShieldSlash },
  { id: 'settings', label: 'Events and settings', icon: Bell },
]

export function Sidebar({
  activeTab,
  onSelect,
  unreadEvents,
  unknownDevices,
  username,
  onLogout,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const handleSelect = (tab: TabId) => {
    onSelect(tab)
    onCloseMobile()
  }

  const content = (
    <div className="flex h-full flex-col bg-[#0f0f10] border-r border-[rgba(237,237,237,0.08)]">
      <div className="flex h-14 items-center justify-between px-4 border-b border-[rgba(237,237,237,0.08)]">
        <div className="flex items-center gap-2.5 min-w-0">
          <KinetixLogo size={28} className="shrink-0" />
          <div className="min-w-0">
            <div className="text-[15px] font-medium text-[#ededed] leading-tight">
              Kinetix
            </div>
            <div className="text-[12px] font-mono-data text-[#85858b] leading-tight mt-0.5">
              192.168.31.0/24
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation menu"
          className="lg:hidden rounded-lg p-1.5 text-[#a1a1a6] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer"
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>

      <nav aria-label="Primary navigation" className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          const active = activeTab === item.id

          let meta: { count: number; dotColor?: string; srText: string } | null = null
          if (item.id === 'settings' && unreadEvents > 0) {
            meta = { count: unreadEvents, dotColor: 'bg-[#e5484d]', srText: `${unreadEvents} unread events` }
          } else if (item.id === 'devices' && unknownDevices > 0) {
            meta = { count: unknownDevices, dotColor: 'bg-[#e5a93c]', srText: `${unknownDevices} unknown devices` }
          }

          return (
            <button
              key={item.id}
              type="button"
              onClick={() => handleSelect(item.id)}
              aria-current={active ? 'page' : undefined}
              className={`w-full h-9 flex items-center justify-between gap-2 rounded-lg px-2.5 text-[14px] font-normal transition-[background-color,color,border-color] duration-150 cursor-pointer border ${
                active
                  ? 'surface-active text-[#ededed] font-medium border-[rgba(237,237,237,0.08)]'
                  : 'text-[#a1a1a6] border-transparent hover:text-[#ededed] hover:bg-[#19191b]'
              }`}
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <span className="w-4 flex items-center justify-center shrink-0">
                  <Icon
                    size={16}
                    weight={active ? 'bold' : 'regular'}
                    className={active ? 'text-[#ededed]' : 'text-[#85858b]'}
                    aria-hidden="true"
                  />
                </span>
                <span className="truncate">{item.label}</span>
              </span>
              {meta && (
                <span className="shrink-0 inline-flex items-center gap-1.5 text-[12px] font-mono-data text-[#85858b]">
                  {meta.dotColor && (
                    <span className={`h-1.5 w-1.5 rounded-full ${meta.dotColor}`} aria-hidden="true" />
                  )}
                  <span aria-hidden="true">{meta.count > 99 ? '99+' : meta.count}</span>
                  <span className="sr-only">{meta.srText}</span>
                </span>
              )}
            </button>
          )
        })}
      </nav>

      <div className="border-t border-[rgba(237,237,237,0.08)] px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[13px] font-medium text-[#ededed] truncate">{username}</div>
            <div className="text-[12px] text-[#85858b]">LAN and VPN only</div>
          </div>
          <button
            type="button"
            onClick={onLogout}
            title="Sign out"
            aria-label="Sign out"
            className="rounded-lg p-2 text-[#85858b] hover:text-[#ededed] hover:bg-[#232325] transition-colors cursor-pointer"
          >
            <SignOut size={16} aria-hidden="true" />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <>
      <aside className="hidden lg:block lg:fixed lg:inset-y-0 lg:left-0 lg:w-[248px] lg:z-30">
        {content}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/70"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative w-64 max-w-[84vw] h-full z-10">{content}</aside>
        </div>
      )}
    </>
  )
}
