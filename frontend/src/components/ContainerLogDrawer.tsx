import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { ArrowsClockwise, MagnifyingGlass, X } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import type { ContainerInfo } from '../types'
import { formatMb } from '../lib/format'

interface ContainerLogDrawerProps {
  container: ContainerInfo | null
  onClose: () => void
}

export function ContainerLogDrawer({ container, onClose }: ContainerLogDrawerProps) {
  const [tail, setTail] = useState(100)
  const [lines, setLines] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('')

  const loadLogs = useCallback(async () => {
    if (!container) return
    setLoading(true)
    setError('')
    try {
      const res = await apiFetch<{ ok: boolean; lines: string[]; error?: string }>(
        `/api/containers/${encodeURIComponent(container.id)}/logs?tail=${tail}`,
      )
      setLines(res.lines || [])
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load logs')
      setLines([])
    } finally {
      setLoading(false)
    }
  }, [container, tail])

  useEffect(() => {
    if (!container) return
    loadLogs()
  }, [container, loadLogs])

  useEffect(() => {
    if (!container) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [container, onClose])

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase()
    if (!q) return lines
    return lines.filter((l) => l.toLowerCase().includes(q))
  }, [lines, filter])

  if (!container) return null

  const running = container.state === 'running'

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-labelledby="clog-title">
      <div className="fixed inset-0 bg-black/70" onClick={onClose} aria-hidden="true" />
      <aside className="relative z-10 w-full max-w-2xl h-full bg-[#19191b] border-l border-[rgba(237,237,237,0.08)] flex flex-col">
        <div className="flex items-start justify-between gap-3 border-b border-[rgba(237,237,237,0.08)] px-5 py-4">
          <div className="min-w-0">
            <h2 id="clog-title" className="text-[15px] font-medium text-[#ededed] truncate">
              {container.name}
            </h2>
            <p className="text-[12px] text-[#85858b] mt-0.5 tabular-nums truncate">
              {container.state} · {container.status}
              {running ? ` · CPU ${container.cpu_pct.toFixed(1)}% · ${formatMb(container.mem_mb)}` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close container logs"
            className="rounded-lg p-1.5 text-[#85858b] hover:text-[#ededed] hover:bg-[#232325] cursor-pointer"
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 border-b border-[rgba(237,237,237,0.08)] px-5 py-3">
          <div className="relative flex-1 min-w-[180px]">
            <MagnifyingGlass size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[#85858b]" aria-hidden="true" />
            <input
              type="search"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter log lines"
              aria-label="Filter log lines"
              className="w-full h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] pl-8 pr-2.5 text-[12px] text-[#ededed] placeholder-[#85858b] focus:border-[#52a8ff] focus:outline-none"
            />
          </div>
          <select
            aria-label="Log tail line count"
            value={tail}
            onChange={(e) => setTail(Number(e.target.value))}
            className="h-8 rounded-lg border border-[rgba(237,237,237,0.1)] bg-[#141415] px-2.5 text-[12px] text-[#ededed]"
          >
            <option value={100}>Last 100</option>
            <option value={250}>Last 250</option>
            <option value={500}>Last 500</option>
          </select>
          <button
            type="button"
            onClick={loadLogs}
            disabled={loading}
            className="btn-secondary inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[12px] cursor-pointer disabled:opacity-60"
          >
            <ArrowsClockwise size={13} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            <span>Refresh</span>
          </button>
        </div>

        <div className="flex-1 overflow-auto bg-[#0f0f10] p-4">
          {error ? (
            <div className="rounded-lg border border-[#e5484d]/30 bg-[#e5484d]/10 px-3 py-2 text-[12px] text-[#f2a2a4]">
              {error}
            </div>
          ) : loading && lines.length === 0 ? (
            <div className="space-y-2">
              {Array.from({ length: 12 }).map((_, i) => (
                <div key={i} className="h-4 skeleton w-full" />
              ))}
            </div>
          ) : filtered.length === 0 ? (
            <div className="text-[12px] text-[#85858b] py-8 text-center">
              {lines.length === 0 ? 'No log output returned' : 'No log lines match the filter'}
            </div>
          ) : (
            <div className="space-y-0.5 text-[12px] leading-relaxed text-[#a1a1a6] tabular-nums">
              {filtered.map((line, i) => {
                const isErr = /\b(error|err|exception|traceback|fatal|crit|fail)\b/i.test(line)
                const isWarn = !isErr && /\b(warn|warning|timeout)\b/i.test(line)
                return (
                  <div
                    key={i}
                    className={`break-words whitespace-pre-wrap px-2 py-0.5 rounded-[4px] hover:bg-[#19191b] ${
                      isErr ? 'text-[#f2a2a4]' : isWarn ? 'text-[#e5c17b]' : 'text-[#c9c9ce]'
                    }`}
                  >
                    {line}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </aside>
    </div>
  )
}
