import React, { useState } from 'react'
import { WarningCircle } from '@phosphor-icons/react'
import { apiFetch } from '../lib/api'
import { KinetixLogo } from './KinetixLogo'

interface LoginViewProps {
  onSuccess: (username: string) => void
}

export function LoginView({ onSuccess }: LoginViewProps) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const res = await apiFetch<{ ok: boolean; username: string }>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      })
      onSuccess(res.username)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed')
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-[#141415] px-4 py-12">
      <div className="w-full max-w-[380px] rounded-[14px] border border-[rgba(237,237,237,0.08)] bg-[#19191b] p-8">
        <div className="mb-6 flex items-center gap-3">
          <KinetixLogo size={36} className="shrink-0" />
          <div className="min-w-0">
            <h1 className="text-[20px] font-medium text-[#ededed] leading-tight">
              Kinetix
            </h1>
            <p className="text-[13px] text-[#85858b] mt-0.5">
              Homelab network monitor
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-[#e5484d]/30 bg-[#e5484d]/10 px-3 py-2.5 text-[12px] text-[#f2a2a4]"
            >
              <WarningCircle size={15} className="shrink-0 mt-0.5 text-[#e5484d]" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}

          <div>
            <label htmlFor="login-username" className="block text-[12px] text-[#a1a1a6] mb-1.5">
              Username
            </label>
            <input
              id="login-username"
              name="username"
              type="text"
              autoComplete="username"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[14px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none transition-colors"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-[12px] text-[#a1a1a6] mb-1.5">
              Password
            </label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full h-9 rounded-lg border border-[rgba(237,237,237,0.12)] bg-[#141415] px-3 text-[14px] text-[#ededed] focus:border-[#52a8ff] focus:outline-none transition-colors"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="btn-primary w-full h-9 rounded-lg text-[13px] font-medium disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
          >
            {loading ? 'Signing in' : 'Sign in'}
          </button>
        </form>

        <p className="mt-6 text-[12px] text-[#85858b] leading-relaxed">
          Credentials are stored in <code className="font-mono-data text-[#a1a1a6]">~/homelab-netmon/.env</code>
        </p>
      </div>
    </main>
  )
}
