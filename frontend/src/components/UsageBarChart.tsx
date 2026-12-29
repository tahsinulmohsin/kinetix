import React, { useMemo, useState } from 'react'
import type { UsageBucket } from '../types'
import { formatBytes } from '../lib/format'

function formatBucketLabel(ts: number, bucketSec: number): string {
  const d = new Date(ts * 1000)
  if (bucketSec >= 86400) {
    return d.toLocaleDateString([], { month: 'short', day: 'numeric' })
  }
  if (bucketSec >= 21600) {
    return d.toLocaleString([], { month: 'short', day: 'numeric', hour12: false, hour: '2-digit' })
  }
  return d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit' })
}

function formatBucketFull(ts: number, bucketSec: number): string {
  const d = new Date(ts * 1000)
  if (bucketSec >= 86400) {
    return d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })
  }
  return d.toLocaleString([], { month: 'short', day: 'numeric', hour12: false, hour: '2-digit', minute: '2-digit' })
}

interface UsageBarChartProps {
  buckets: UsageBucket[]
  bucketSec: number
  loading: boolean
}

export function UsageBarChart({ buckets, bucketSec, loading }: UsageBarChartProps) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const W = 960
  const H = 260
  const PAD_L = 62
  const PAD_R = 14
  const PAD_T = 16
  const PAD_B = 30
  const innerW = W - PAD_L - PAD_R
  const innerH = H - PAD_T - PAD_B

  const maxTotal = useMemo(() => {
    let m = 1024 * 1024 // 1 MB floor
    for (const b of buckets) {
      const tot = b.down_bytes + b.up_bytes
      if (tot > m) m = tot
    }
    return m * 1.15
  }, [buckets])

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => maxTotal * f)
  const stepX = buckets.length > 0 ? innerW / buckets.length : innerW
  const barW = Math.max(4, Math.min(36, stepX * 0.68))

  const labelIndices = useMemo(() => {
    if (buckets.length <= 1) return buckets.length ? [0] : []
    const count = Math.min(7, buckets.length)
    const out: number[] = []
    for (let i = 0; i < count; i++) {
      out.push(Math.round((i / Math.max(1, count - 1)) * (buckets.length - 1)))
    }
    return Array.from(new Set(out))
  }, [buckets])

  const hovered = hoverIdx !== null && buckets[hoverIdx] ? buckets[hoverIdx] : null

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <div className="flex items-center gap-5 text-[12px]">
          <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
            <span className="h-2.5 w-2.5 rounded-[2px] bg-[#4cc38a]" aria-hidden="true" />
            Downloaded
            {hovered && <span className="text-[#ededed] tabular-nums">{formatBytes(hovered.down_bytes)}</span>}
          </span>
          <span className="inline-flex items-center gap-2 text-[#a1a1a6]">
            <span className="h-2.5 w-2.5 rounded-[2px] bg-[#52a8ff]" aria-hidden="true" />
            Uploaded
            {hovered && <span className="text-[#ededed] tabular-nums">{formatBytes(hovered.up_bytes)}</span>}
          </span>
        </div>
        <span className="text-[12px] text-[#85858b] tabular-nums">
          {hovered
            ? `${formatBucketFull(hovered.ts, bucketSec)} · Total ${formatBytes(hovered.down_bytes + hovered.up_bytes)}`
            : 'Hover a bar for interval details'}
        </span>
      </div>

      {loading && buckets.length === 0 ? (
        <div className="h-[260px] skeleton w-full" />
      ) : buckets.length === 0 ? (
        <div className="h-[260px] flex items-center justify-center rounded-lg border border-dashed border-[rgba(237,237,237,0.12)] text-[13px] text-[#85858b]">
          No bandwidth usage recorded in this window yet
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full h-auto block select-none"
          role="img"
          aria-label="Bandwidth consumption bar chart"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {yTicks.map((val) => {
            const y = PAD_T + innerH - (val / maxTotal) * innerH
            return (
              <g key={val}>
                <line
                  x1={PAD_L}
                  y1={y}
                  x2={W - PAD_R}
                  y2={y}
                  stroke="rgba(237,237,237,0.06)"
                  strokeWidth="1"
                />
                <text
                  x={PAD_L - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  fill="#85858b"
                  fontSize="10"
                  fontFamily="var(--font-sans)"
                >
                  {formatBytes(val)}
                </text>
              </g>
            )
          })}

          {buckets.map((b, idx) => {
            const cx = PAD_L + idx * stepX + stepX / 2
            const x = cx - barW / 2
            const dlH = (b.down_bytes / maxTotal) * innerH
            const ulH = (b.up_bytes / maxTotal) * innerH
            const dlY = PAD_T + innerH - dlH
            const ulY = dlY - ulH
            const isHover = hoverIdx === idx

            return (
              <g
                key={b.ts}
                onMouseEnter={() => setHoverIdx(idx)}
                style={{ cursor: 'default' }}
              >
                <rect
                  x={PAD_L + idx * stepX}
                  y={PAD_T}
                  width={stepX}
                  height={innerH}
                  fill={isHover ? 'rgba(237,237,237,0.04)' : 'transparent'}
                />
                {dlH > 0 && (
                  <rect
                    x={x}
                    y={dlY}
                    width={barW}
                    height={Math.max(1, dlH)}
                    rx={ulH > 0 ? 0 : 2}
                    fill="#4cc38a"
                    opacity={isHover ? 1 : 0.85}
                  />
                )}
                {ulH > 0 && (
                  <rect
                    x={x}
                    y={ulY}
                    width={barW}
                    height={Math.max(1, ulH)}
                    rx={2}
                    fill="#52a8ff"
                    opacity={isHover ? 1 : 0.85}
                  />
                )}
              </g>
            )
          })}

          {labelIndices.map((idx) => (
            <text
              key={idx}
              x={PAD_L + idx * stepX + stepX / 2}
              y={H - 8}
              textAnchor="middle"
              fill="#85858b"
              fontSize="10"
              fontFamily="var(--font-sans)"
            >
              {formatBucketLabel(buckets[idx].ts, bucketSec)}
            </text>
          ))}
        </svg>
      )}
    </section>
  )
}
