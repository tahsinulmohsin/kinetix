import React from 'react'
import { BatteryCharging, Cpu, HardDrive, Lightning, Memory, Thermometer } from '@phosphor-icons/react'
import type { HostVitals } from '../types'
import { formatDuration } from '../lib/format'

interface HostVitalsStripProps {
  vitals?: HostVitals | null
}

export function HostVitalsStrip({ vitals }: HostVitalsStripProps) {
  if (!vitals) return null

  const temp = vitals.cpu_temp_c
  const tempColor =
    temp === null
      ? 'text-[#85858b]'
      : temp >= 90
        ? 'text-[#e5484d]'
        : temp >= 78
          ? 'text-[#e5a93c]'
          : 'text-[#4cc38a]'

  const diskPct = vitals.disk_pct || 0
  const diskColor =
    diskPct >= 92 ? 'bg-[#e5484d]' : diskPct >= 82 ? 'bg-[#e5a93c]' : 'bg-[#a1a1a6]'
  const diskText =
    diskPct >= 92 ? 'text-[#e5484d]' : diskPct >= 82 ? 'text-[#e5a93c]' : 'text-[#ededed]'

  const onBattery = vitals.has_battery && vitals.ac_online === false

  return (
    <div className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] px-5 py-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-2.5 text-[12px] tabular-nums">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <span className="inline-flex items-center gap-1.5 text-[#a1a1a6]">
          <Cpu size={14} className="text-[#85858b]" aria-hidden="true" />
          CPU <span className="text-[#ededed] font-medium">{vitals.cpu_pct.toFixed(0)}%</span>
          <span className="text-[#85858b]">({vitals.loadavg?.[0]?.toFixed(2) ?? '0.00'})</span>
        </span>

        <span className="inline-flex items-center gap-1.5 text-[#a1a1a6]">
          <Thermometer size={14} className={tempColor} aria-hidden="true" />
          Temp{' '}
          <span className={`font-medium ${tempColor}`}>
            {temp !== null ? `${temp.toFixed(0)}°C` : '—'}
          </span>
        </span>

        <span className="inline-flex items-center gap-1.5 text-[#a1a1a6]">
          <Memory size={14} className="text-[#85858b]" aria-hidden="true" />
          RAM{' '}
          <span className="text-[#ededed] font-medium">
            {vitals.mem_used_gb.toFixed(1)} / {vitals.mem_total_gb.toFixed(1)} GB
          </span>
          <span className="text-[#85858b]">({vitals.mem_pct.toFixed(0)}%)</span>
        </span>

        <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
          <HardDrive size={14} className="text-[#85858b]" aria-hidden="true" />
          <span>Disk</span>
          <span className="hidden sm:inline-block w-14 h-1 rounded-full bg-[#232325] overflow-hidden">
            <span
              className={`block h-full rounded-full ${diskColor}`}
              style={{ width: `${Math.min(100, Math.max(2, diskPct))}%` }}
            />
          </span>
          <span className={`font-medium ${diskText}`}>{diskPct.toFixed(0)}%</span>
          <span className="text-[#85858b]">{vitals.disk_free_gb.toFixed(0)} GB free</span>
        </span>
      </div>

      <div className="flex items-center gap-4">
        {vitals.has_battery && (
          <span
            className={`inline-flex items-center gap-1.5 ${
              onBattery ? 'text-[#e5a93c]' : 'text-[#a1a1a6]'
            }`}
          >
            {onBattery ? (
              <BatteryCharging size={14} className="text-[#e5a93c]" aria-hidden="true" />
            ) : (
              <Lightning size={14} className="text-[#4cc38a]" aria-hidden="true" />
            )}
            <span>{onBattery ? 'Battery' : 'AC power'}</span>
            {vitals.battery_pct !== null && (
              <span className="font-medium text-[#ededed]">{vitals.battery_pct}%</span>
            )}
          </span>
        )}
        {vitals.uptime_sec > 0 && (
          <span className="text-[#85858b]">
            Up <span className="text-[#a1a1a6]">{formatDuration(vitals.uptime_sec)}</span>
          </span>
        )}
      </div>
    </div>
  )
}
