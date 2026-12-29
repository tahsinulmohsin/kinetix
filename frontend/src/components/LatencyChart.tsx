import React, { useMemo, useState } from 'react'
import type { TelemetryPoint, TelemetryTarget } from '../types'
import { formatMs, formatShortTime } from '../lib/format'

const RANGES = ['15m', '1h', '6h', '24h', '7d'] as const
type MetricMode = 'latency' | 'jitter' | 'loss'

// One lead accent (#52a8ff) plus quiet neutral/toned companions
const SERIES_STYLES = [
  { color: '#4cc38a', dash: undefined, width: 1.75 },
  { color: '#52a8ff', dash: undefined, width: 2 },
  { color: '#a1a1a6', dash: '5 4', width: 1.5 },
  { color: '#85858b', dash: '2 3', width: 1.5 },
]

interface LatencyChartProps {
  targets: TelemetryTarget[]
  series: Record<string, TelemetryPoint[]>
  range: string
  onRangeChange: (r: string) => void
  loading: boolean
}

export function LatencyChart({ targets, series, range, onRangeChange, loading }: LatencyChartProps) {
  const [metric, setMetric] = useState<MetricMode>('latency')
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const icmpTargets = useMemo(() => {
    const ic = targets.filter((t) => t.probe_type === 'icmp')
    return ic.length > 0 ? ic : targets
  }, [targets])

  const { timestamps, lookupByTarget, yMax } = useMemo(() => {
    const tsSet = new Set<number>()
    const lookup: Record<string, Map<number, TelemetryPoint>> = {}
    let maxVal = metric === 'loss' ? 10 : 5

    for (const t of icmpTargets) {
      const m = new Map<number, TelemetryPoint>()
      const pts = series[String(t.id)] || []
      for (const p of pts) {
        tsSet.add(p.ts)
        m.set(p.ts, p)
        const v =
          metric === 'latency' ? p.latency_ms : metric === 'jitter' ? p.jitter_ms : p.packet_loss_pct
        if (v !== null && v !== undefined && v > maxVal) maxVal = v
      }
      lookup[String(t.id)] = m
    }
    const sorted = Array.from(tsSet).sort((a, b) => a - b)
    const paddedMax =
      metric === 'loss' ? Math.min(100, Math.max(10, Math.ceil(maxVal / 10) * 10)) : Math.ceil(maxVal * 1.2)
    return { timestamps: sorted, lookupByTarget: lookup, yMax: paddedMax }
  }, [icmpTargets, series, metric])

  const W = 760
  const H = 280
  const PAD_L = 44
  const PAD_R = 12
  const PAD_T = 16
  const PAD_B = 28
  const innerW = W - PAD_L - PAD_R
  const innerH = H - PAD_T - PAD_B

  const xFor = (idx: number) =>
    timestamps.length <= 1 ? PAD_L + innerW / 2 : PAD_L + (idx / (timestamps.length - 1)) * innerW
  const yFor = (val: number) => PAD_T + innerH - (Math.min(yMax, Math.max(0, val)) / yMax) * innerH

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => yMax * f)
  const xTickIndices = useMemo(() => {
    if (timestamps.length <= 1) return timestamps.length ? [0] : []
    const steps = Math.min(5, timestamps.length - 1)
    const out: number[] = []
    for (let i = 0; i <= steps; i++) {
      out.push(Math.round((i / steps) * (timestamps.length - 1)))
    }
    return Array.from(new Set(out))
  }, [timestamps])

  const activeTs = hoverIdx !== null && timestamps[hoverIdx] ? timestamps[hoverIdx] : null

  return (
    <section className="rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-5 flex flex-col">
      <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3 mb-4">
        <div>
          <h2 className="text-[15px] font-medium text-[#ededed]">
            Gateway vs ISP latency
          </h2>
          <p className="text-[12px] text-[#85858b] mt-0.5">
            Local hop compared against external DNS probes
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
            role="tablist"
            aria-label="Telemetry metric"
          >
            {([
              ['latency', 'Latency'],
              ['jitter', 'Jitter'],
              ['loss', 'Loss'],
            ] as const).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={metric === id}
                onClick={() => setMetric(id)}
                className={`rounded-[6px] px-2.5 py-1 text-[12px] transition-colors cursor-pointer ${
                  metric === id
                    ? 'surface-active text-[#ededed] font-medium'
                    : 'text-[#85858b] hover:text-[#ededed]'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div
            className="inline-flex rounded-lg border border-[rgba(237,237,237,0.08)] bg-[#141415] p-0.5"
            role="tablist"
            aria-label="Time range"
          >
            {RANGES.map((r) => (
              <button
                key={r}
                type="button"
                role="tab"
                aria-selected={range === r}
                onClick={() => onRangeChange(r)}
                className={`rounded-[6px] px-2 py-1 text-[12px] font-mono-data transition-colors cursor-pointer ${
                  range === r
                    ? 'surface-active text-[#ededed]'
                    : 'text-[#85858b] hover:text-[#ededed]'
                }`}
              >
                {r}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Inline readout legend */}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 mb-4 text-[12px]">
        {icmpTargets.map((t, i) => {
          const st = SERIES_STYLES[i % SERIES_STYLES.length]
          const pt = activeTs
            ? lookupByTarget[String(t.id)]?.get(activeTs)
            : (series[String(t.id)] || []).slice(-1)[0]
          const val = pt
            ? metric === 'latency'
              ? formatMs(pt.latency_ms)
              : metric === 'jitter'
                ? formatMs(pt.jitter_ms)
                : `${pt.packet_loss_pct.toFixed(1)}%`
            : '—'
          return (
            <div key={t.id} className="inline-flex items-center gap-2 text-[#a1a1a6]">
              <svg width="16" height="6" aria-hidden="true">
                <line
                  x1="0"
                  y1="3"
                  x2="16"
                  y2="3"
                  stroke={st.color}
                  strokeWidth={st.width}
                  strokeDasharray={st.dash}
                />
              </svg>
              <span>{t.name}</span>
              <span className="font-mono-data text-[#ededed]">{val}</span>
            </div>
          )
        })}
        {activeTs && (
          <span className="ml-auto font-mono-data text-[#85858b]">
            {formatShortTime(activeTs, range)}
          </span>
        )}
      </div>

      {loading && timestamps.length === 0 ? (
        <div className="h-[280px] skeleton w-full" />
      ) : timestamps.length === 0 ? (
        <div className="h-[280px] flex items-center justify-center rounded-lg border border-dashed border-[rgba(237,237,237,0.12)] text-[13px] text-[#85858b]">
          Collecting initial ping samples
        </div>
      ) : (
        <div className="relative w-full overflow-hidden">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="w-full h-auto block select-none"
            role="img"
            aria-label={`${metric} telemetry chart for gateway and ISP probes`}
            onMouseLeave={() => setHoverIdx(null)}
            onMouseMove={(e) => {
              const rect = e.currentTarget.getBoundingClientRect()
              const relX = ((e.clientX - rect.left) / rect.width) * W
              const clamped = Math.max(PAD_L, Math.min(W - PAD_R, relX))
              const ratio = (clamped - PAD_L) / innerW
              const idx = Math.round(ratio * (timestamps.length - 1))
              setHoverIdx(Math.max(0, Math.min(timestamps.length - 1, idx)))
            }}
          >
            <defs>
              <linearGradient id="ispArea" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#52a8ff" stopOpacity="0.14" />
                <stop offset="100%" stopColor="#52a8ff" stopOpacity="0" />
              </linearGradient>
            </defs>

            {yTicks.map((val) => {
              const y = yFor(val)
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
                    {metric === 'loss' ? `${Math.round(val)}%` : `${val < 10 ? val.toFixed(1) : Math.round(val)}`}
                  </text>
                </g>
              )
            })}

            {xTickIndices.map((idx) => (
              <text
                key={idx}
                x={xFor(idx)}
                y={H - 8}
                textAnchor="middle"
                fill="#85858b"
                fontSize="10"
                fontFamily="var(--font-sans)"
              >
                {formatShortTime(timestamps[idx], range)}
              </text>
            ))}

            {icmpTargets.map((t, i) => {
              const st = SERIES_STYLES[i % SERIES_STYLES.length]
              const m = lookupByTarget[String(t.id)]
              let d = ''
              let areaD = ''
              let firstX = 0
              let lastX = 0
              let drawing = false
              const lossMarkers: Array<{ x: number; y: number; key: string }> = []

              timestamps.forEach((ts, idx) => {
                const pt = m?.get(ts)
                const raw = pt
                  ? metric === 'latency'
                    ? pt.latency_ms
                    : metric === 'jitter'
                      ? pt.jitter_ms
                      : pt.packet_loss_pct
                  : null
                if (raw === null || raw === undefined) {
                  drawing = false
                  if (pt && pt.packet_loss_pct >= 100) {
                    lossMarkers.push({ x: xFor(idx), y: PAD_T + 8, key: `${t.id}-${ts}` })
                  }
                  return
                }
                const x = xFor(idx)
                const y = yFor(raw)
                if (!drawing) {
                  firstX = x
                  d += ` M ${x.toFixed(1)} ${y.toFixed(1)}`
                  areaD = `M ${x.toFixed(1)} ${(PAD_T + innerH).toFixed(1)} L ${x.toFixed(1)} ${y.toFixed(1)}`
                } else {
                  d += ` L ${x.toFixed(1)} ${y.toFixed(1)}`
                  areaD += ` L ${x.toFixed(1)} ${y.toFixed(1)}`
                }
                lastX = x
                drawing = true
                if (metric !== 'loss' && pt && pt.packet_loss_pct > 0) {
                  lossMarkers.push({ x, y, key: `${t.id}-${ts}` })
                }
              })

              if (i === 1 && areaD && lastX > firstX) {
                areaD += ` L ${lastX.toFixed(1)} ${(PAD_T + innerH).toFixed(1)} Z`
              }

              return (
                <g key={t.id}>
                  {i === 1 && areaD && lastX > firstX && (
                    <path d={areaD} fill="url(#ispArea)" />
                  )}
                  <path
                    d={d}
                    fill="none"
                    stroke={st.color}
                    strokeWidth={st.width}
                    strokeDasharray={st.dash}
                    strokeLinejoin="round"
                    strokeLinecap="round"
                  />
                  {lossMarkers.map((lm) => (
                    <circle
                      key={lm.key}
                      cx={lm.x}
                      cy={lm.y}
                      r="3.5"
                      fill="#e5484d"
                      stroke="#19191b"
                      strokeWidth="1.2"
                    />
                  ))}
                </g>
              )
            })}

            {hoverIdx !== null && timestamps[hoverIdx] !== undefined && (
              <line
                x1={xFor(hoverIdx)}
                y1={PAD_T}
                x2={xFor(hoverIdx)}
                y2={PAD_T + innerH}
                stroke="rgba(237,237,237,0.22)"
                strokeWidth="1"
              />
            )}
          </svg>
        </div>
      )}
    </section>
  )
}
