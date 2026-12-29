import React from 'react'
import { Info, Warning, WarningOctagon, X } from '@phosphor-icons/react'
import type { EventItem } from '../types'

interface ToastStackProps {
  toasts: EventItem[]
  onDismiss: (id: number) => void
}

export function ToastStack({ toasts, onDismiss }: ToastStackProps) {
  if (toasts.length === 0) return null

  return (
    <div
      className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 w-80 max-w-[calc(100vw-2rem)]"
      aria-live="polite"
      aria-atomic="false"
    >
      {toasts.map((t) => {
        const isCrit = t.severity === 'critical'
        const isWarn = t.severity === 'warning'
        const border = isCrit
          ? 'border-[#e5484d]/35'
          : isWarn
            ? 'border-[#e5a93c]/35'
            : 'border-[rgba(237,237,237,0.12)]'
        const Icon = isCrit ? WarningOctagon : isWarn ? Warning : Info
        const iconColor = isCrit ? 'text-[#e5484d]' : isWarn ? 'text-[#e5a93c]' : 'text-[#a1a1a6]'

        return (
          <div
            key={t.id}
            role={isCrit ? 'alert' : 'status'}
            className={`flex items-start gap-2.5 rounded-xl border ${border} bg-[#232325] px-3.5 py-3 text-[12px]`}
          >
            <Icon size={16} className={`shrink-0 mt-0.5 ${iconColor}`} aria-hidden="true" />
            <div className="min-w-0 flex-1">
              <div className="font-medium text-[#ededed]">{t.title}</div>
              {t.detail && <div className="text-[#a1a1a6] mt-0.5 break-words">{t.detail}</div>}
            </div>
            <button
              type="button"
              onClick={() => onDismiss(t.id)}
              aria-label="Dismiss notification"
              className="text-[#85858b] hover:text-[#ededed] p-0.5 transition-colors cursor-pointer"
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        )
      })}
    </div>
  )
}
