import React, { useEffect, useState } from 'react'
import { KinetixLogo } from './KinetixLogo'

interface PreloaderProps {
  visible: boolean
  subtitle?: string
}

export function Preloader({ visible, subtitle = 'Initializing telemetry' }: PreloaderProps) {
  const [mounted, setMounted] = useState(visible)

  useEffect(() => {
    if (visible) {
      setMounted(true)
      return
    }
    const timer = setTimeout(() => setMounted(false), 220)
    return () => clearTimeout(timer)
  }, [visible])

  if (!mounted) return null

  return (
    <div
      role="status"
      aria-live="polite"
      aria-label="Loading Kinetix"
      className={`fixed inset-0 z-[100] bg-[#141415] flex flex-col items-center justify-center transition-opacity duration-200 ${
        visible ? 'opacity-100' : 'opacity-0 pointer-events-none'
      }`}
    >
      <KinetixLogo size={52} animated />
      <div className="text-[18px] font-medium tracking-[-0.02em] text-[#ededed] mt-4">
        Kinetix
      </div>
      <div className="text-[12px] text-[#85858b] mt-1">
        {subtitle}
      </div>
      <div className="relative w-[120px] h-[2px] bg-[#232325] overflow-hidden rounded-full mt-5">
        <div className="kinetix-loader-bar absolute inset-y-0 w-10 rounded-full" />
      </div>
    </div>
  )
}
