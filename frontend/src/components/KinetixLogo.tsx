import React, { useId } from 'react'

interface KinetixLogoProps {
  size?: number
  animated?: boolean
  className?: string
}

export function KinetixLogo({ size = 32, animated = false, className = '' }: KinetixLogoProps) {
  const gradId = useId()

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradId} x1="32" y1="1.5" x2="32" y2="62.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1e1e21" />
          <stop offset="100%" stopColor="#101012" />
        </linearGradient>
      </defs>
      <rect
        x="1.5"
        y="1.5"
        width="61"
        height="61"
        rx="14.5"
        fill={`url(#${gradId})`}
        stroke="rgba(237,237,237,0.14)"
        strokeWidth="1.25"
      />
      <path
        d="M 16 2.25 H 48"
        stroke="rgba(255,255,255,0.12)"
        strokeWidth="1"
        strokeLinecap="round"
      />
      <rect x="16.5" y="15.5" width="6.5" height="33" rx="3.25" fill="#ededed" />
      <path
        d="M 45 17 L 28.5 31.5"
        stroke="#4cc38a"
        strokeWidth="6"
        strokeLinecap="round"
        className={animated ? 'kinetix-arm-in' : undefined}
      />
      <path
        d="M 34.5 36 L 45 47.5"
        stroke="#52a8ff"
        strokeWidth="6"
        strokeLinecap="round"
        className={animated ? 'kinetix-arm-out' : undefined}
      />
    </svg>
  )
}
