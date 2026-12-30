import React, { useCallback, useEffect, useState } from 'react'
import { ApiError, apiFetch, buildWsUrl } from './lib/api'
import type {
  ActiveByDeviceResponse,
  BandwidthResponse,
  ContainerInfo,
  DeviceActiveServices,
  DeviceInfo,
  EventItem,
  OverviewData,
  TabId,
  TelemetryResponse,
} from './types'
import { Sidebar } from './components/Sidebar'
import { TopBar } from './components/TopBar'
import { LoginView } from './components/LoginView'
import { Preloader } from './components/Preloader'
import { ToastStack } from './components/ToastStack'
import { ContainerLogDrawer } from './components/ContainerLogDrawer'
import { CommandPalette } from './components/CommandPalette'
import { OverviewPage } from './pages/OverviewPage'
import { BandwidthPage } from './pages/BandwidthPage'
import { ActiveServicesPage } from './pages/ActiveServicesPage'
import { DevicesPage } from './pages/DevicesPage'
import { ContentBlockingPage } from './pages/ContentBlockingPage'
import { EventsSettingsPage } from './pages/EventsSettingsPage'

export function App() {
  const [authState, setAuthState] = useState<'checking' | 'unauthenticated' | 'authenticated'>('checking')
  const [minDelayDone, setMinDelayDone] = useState(false)
  const [preloaderTimedOut, setPreloaderTimedOut] = useState(false)
  const [username, setUsername] = useState('admin')
  const [activeTab, setActiveTab] = useState<TabId>('overview')
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [livePaused, setLivePaused] = useState(false)
  const [wsConnected, setWsConnected] = useState(false)
  const [lastUpdated, setLastUpdated] = useState<number | null>(null)

  const [overview, setOverview] = useState<OverviewData | null>(null)
  const [bandwidth, setBandwidth] = useState<BandwidthResponse | null>(null)
  const [bandwidthRange, setBandwidthRange] = useState('2m')
  const [bandwidthLoading, setBandwidthLoading] = useState(true)
  const [activeDevices, setActiveDevices] = useState<DeviceActiveServices[]>([])
  const [activeDevicesLoading, setActiveDevicesLoading] = useState(true)
  const [telemetry, setTelemetry] = useState<TelemetryResponse | null>(null)
  const [telemetryRange, setTelemetryRange] = useState('1h')
  const [telemetryLoading, setTelemetryLoading] = useState(true)
  const [containers, setContainers] = useState<ContainerInfo[]>([])
  const [dockerAvailable, setDockerAvailable] = useState(true)
  const [dockerError, setDockerError] = useState('')
  const [toasts, setToasts] = useState<EventItem[]>([])
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [paletteDevices, setPaletteDevices] = useState<DeviceInfo[]>([])
  const [logContainer, setLogContainer] = useState<ContainerInfo | null>(null)
  const [pendingDeviceId, setPendingDeviceId] = useState<number | null>(null)
  const [pendingBlockingDeviceId, setPendingBlockingDeviceId] = useState<number | null>(null)
  const [pendingActivitySearch, setPendingActivitySearch] = useState('')

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPaletteOpen((v) => !v)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    if (!paletteOpen || authState !== 'authenticated') return
    apiFetch<{ devices: DeviceInfo[] }>('/api/devices')
      .then((res) => setPaletteDevices(res.devices || []))
      .catch(() => {})
  }, [paletteOpen, authState])

  // Initial auth check + preloader timing
  useEffect(() => {
    const minTimer = setTimeout(() => setMinDelayDone(true), 450)
    const maxTimer = setTimeout(() => setPreloaderTimedOut(true), 2200)
    apiFetch<{ authenticated: boolean; username: string }>('/api/auth/me')
      .then((res) => {
        setUsername(res.username)
        setAuthState('authenticated')
      })
      .catch(() => setAuthState('unauthenticated'))
    return () => {
      clearTimeout(minTimer)
      clearTimeout(maxTimer)
    }
  }, [])

  const refreshOverview = useCallback(async () => {
    try {
      const ov = await apiFetch<OverviewData>('/api/overview')
      setOverview(ov)
      setLastUpdated(Math.floor(Date.now() / 1000))
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthState('unauthenticated')
      }
    }
  }, [])

  const refreshContainers = useCallback(async () => {
    try {
      const res = await apiFetch<{ available: boolean; error: string; containers: ContainerInfo[] }>('/api/containers')
      setDockerAvailable(res.available)
      setDockerError(res.error)
      setContainers(res.containers)
    } catch {
      // handled on overview
    }
  }, [])

  const refreshTelemetry = useCallback(async (rangeKey: string) => {
    setTelemetryLoading(true)
    try {
      const res = await apiFetch<TelemetryResponse>(`/api/telemetry?range=${encodeURIComponent(rangeKey)}`)
      setTelemetry(res)
    } finally {
      setTelemetryLoading(false)
    }
  }, [])

  const refreshBandwidth = useCallback(async (rangeKey: string) => {
    setBandwidthLoading(true)
    try {
      const res = await apiFetch<BandwidthResponse>(`/api/bandwidth?range=${encodeURIComponent(rangeKey)}`)
      setBandwidth(res)
    } finally {
      setBandwidthLoading(false)
    }
  }, [])

  const refreshIsp = useCallback(async () => {
    try {
      const res = await apiFetch<{ isp: OverviewData['isp'] }>('/api/isp/refresh', { method: 'POST' })
      setOverview((prev) => (prev ? { ...prev, isp: res.isp } : prev))
    } catch {
      // ignore transient error
    }
  }, [])

  const handleQuickAction = useCallback(async (action: 'scan' | 'sync_names' | 'refresh_isp' | 'refresh_speedtest' | 'export_backup') => {
    try {
      if (action === 'scan') {
        await apiFetch('/api/devices/scan', { method: 'POST' })
        refreshOverview()
      } else if (action === 'sync_names') {
        await apiFetch('/api/devices/sync-router-names', { method: 'POST' })
      } else if (action === 'refresh_isp') {
        await refreshIsp()
      } else if (action === 'refresh_speedtest') {
        await apiFetch('/api/speedtest/refresh', { method: 'POST' })
        refreshOverview()
      } else if (action === 'export_backup') {
        const data = await apiFetch<Record<string, unknown>>('/api/backup/export')
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = `kinetix-backup-${new Date().toISOString().slice(0, 10)}.json`
        a.click()
        URL.revokeObjectURL(url)
      }
    } catch {
      // surfaced in respective tabs
    }
  }, [refreshIsp, refreshOverview])

  const refreshActiveDevices = useCallback(async () => {
    try {
      const res = await apiFetch<ActiveByDeviceResponse>('/api/activity/by-device?window=300')
      setActiveDevices(res.devices)
    } catch {
      // ignore transient poll error
    } finally {
      setActiveDevicesLoading(false)
    }
  }, [])

  useEffect(() => {
    if (authState !== 'authenticated') return
    refreshOverview()
    refreshContainers()
    refreshTelemetry(telemetryRange)
    refreshActiveDevices()
  }, [authState, telemetryRange, refreshOverview, refreshContainers, refreshTelemetry, refreshActiveDevices])

  useEffect(() => {
    if (authState !== 'authenticated') return
    refreshBandwidth(bandwidthRange)
  }, [authState, bandwidthRange, refreshBandwidth])

  // Periodic background overview refresh (10s/15s) while not paused
  useEffect(() => {
    if (authState !== 'authenticated' || livePaused) return
    const id = setInterval(() => {
      refreshOverview()
      refreshActiveDevices()
    }, 10000)
    return () => clearInterval(id)
  }, [authState, livePaused, refreshOverview, refreshActiveDevices])

  // Telemetry & Events WebSockets
  useEffect(() => {
    if (authState !== 'authenticated' || livePaused) {
      setWsConnected(false)
      return
    }
    let closed = false
    let wsTel: WebSocket | null = null
    let wsEv: WebSocket | null = null
    let tRetry: ReturnType<typeof setTimeout> | null = null
    let eRetry: ReturnType<typeof setTimeout> | null = null

    const connectTelemetry = () => {
      if (closed) return
      wsTel = new WebSocket(buildWsUrl('/ws/telemetry'))
      wsTel.onopen = () => setWsConnected(true)
      wsTel.onclose = () => {
        setWsConnected(false)
        if (!closed) tRetry = setTimeout(connectTelemetry, 3000)
      }
      wsTel.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'containers' && Array.isArray(msg.containers)) {
            setContainers(msg.containers)
            setDockerAvailable(Boolean(msg.available))
            setLastUpdated(Math.floor(Date.now() / 1000))
          } else if (msg.type === 'bandwidth_tick' && msg.network) {
            setLastUpdated(msg.ts || Math.floor(Date.now() / 1000))
            setBandwidth((prev) => {
              const nextSeries = prev ? [...prev.series] : []
              if (bandwidthRange === '2m') {
                nextSeries.push({
                  ts: msg.ts,
                  down_bps: msg.network.down_bps,
                  up_bps: msg.network.up_bps,
                })
                if (nextSeries.length > 90) nextSeries.shift()
              }
              return {
                range: prev?.range || bandwidthRange,
                ts: msg.ts,
                source: msg.source || prev?.source || 'host_interface',
                router_status: msg.router_status || prev?.router_status || { state: 'unconfigured', message: '', url: '', last_success: null },
                network: msg.network,
                series: nextSeries,
                devices: Array.isArray(msg.devices) ? msg.devices : prev?.devices || [],
              }
            })
          } else if (msg.type === 'telemetry_sample' && Array.isArray(msg.samples)) {
            setLastUpdated(msg.ts || Math.floor(Date.now() / 1000))
            setOverview((prev) => {
              if (!prev) return prev
              return { ...prev, targets: msg.samples }
            })
            setTelemetry((prev) => {
              if (!prev) return prev
              const nextSeries = { ...prev.series }
              for (const s of msg.samples) {
                const k = String(s.target_id)
                const arr = nextSeries[k] ? [...nextSeries[k]] : []
                arr.push({
                  ts: msg.ts,
                  latency_ms: s.latency_ms,
                  jitter_ms: s.jitter_ms,
                  packet_loss_pct: s.packet_loss_pct,
                  is_up: s.is_up ? 1 : 0,
                })
                if (arr.length > 600) arr.shift()
                nextSeries[k] = arr
              }
              return { ...prev, series: nextSeries }
            })
          }
        } catch {
          // ignore
        }
      }
    }

    const connectEvents = () => {
      if (closed) return
      wsEv = new WebSocket(buildWsUrl('/ws/events'))
      wsEv.onclose = () => {
        if (!closed) eRetry = setTimeout(connectEvents, 3500)
      }
      wsEv.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'event' && msg.event) {
            const incoming = msg.event as EventItem
            setToasts((prev) => [incoming, ...prev].slice(0, 4))
            setOverview((prev) => (prev ? { ...prev, unread_events: prev.unread_events + 1 } : prev))
            setTimeout(() => {
              setToasts((prev) => prev.filter((x) => x.id !== incoming.id))
            }, 8000)
          }
        } catch {
          // ignore
        }
      }
    }

    connectTelemetry()
    connectEvents()

    return () => {
      closed = true
      if (tRetry) clearTimeout(tRetry)
      if (eRetry) clearTimeout(eRetry)
      wsTel?.close()
      wsEv?.close()
    }
  }, [authState, livePaused, bandwidthRange])

  const handleLogout = async () => {
    await apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
    setAuthState('unauthenticated')
  }

  const isReady =
    authState === 'unauthenticated' ||
    (authState === 'authenticated' && overview !== null)
  const showPreloader = !preloaderTimedOut && (!minDelayDone || !isReady)
  const preloaderSubtitle =
    authState === 'checking'
      ? 'Checking session'
      : authState === 'authenticated' && overview === null
        ? 'Loading telemetry'
        : 'Ready'

  if (authState === 'checking') {
    return <Preloader visible={true} subtitle={preloaderSubtitle} />
  }

  if (authState === 'unauthenticated') {
    return (
      <>
        <LoginView
          onSuccess={(u) => {
            setUsername(u)
            setAuthState('authenticated')
          }}
        />
        <Preloader visible={showPreloader} subtitle={preloaderSubtitle} />
      </>
    )
  }

  return (
    <div className="min-h-screen bg-[#141415] text-[#ededed]">
      <Preloader visible={showPreloader} subtitle={preloaderSubtitle} />
      <Sidebar
        activeTab={activeTab}
        onSelect={setActiveTab}
        unreadEvents={overview?.unread_events || 0}
        unknownDevices={overview?.devices.unknown || 0}
        username={username}
        onLogout={handleLogout}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
      />

      <div className="lg:pl-[248px] min-h-screen flex flex-col">
        <TopBar
          activeTab={activeTab}
          wsConnected={wsConnected}
          livePaused={livePaused}
          onTogglePause={() => setLivePaused((p) => !p)}
          lastUpdated={lastUpdated}
          overview={overview}
          liveSpeed={bandwidth?.network ? { down_bps: bandwidth.network.down_bps, up_bps: bandwidth.network.up_bps } : null}
          onOpenMobileNav={() => setMobileNavOpen(true)}
          onOpenCommandPalette={() => setPaletteOpen(true)}
        />

        <main className="flex-1 p-4 lg:p-8 max-w-[1440px] w-full mx-auto">
          {activeTab === 'overview' && (
            <OverviewPage
              overview={overview}
              livePaused={livePaused}
              onRefreshIsp={refreshIsp}
              bandwidth={bandwidth}
              bandwidthRange={bandwidthRange}
              onBandwidthRangeChange={(r) => setBandwidthRange(r)}
              bandwidthLoading={bandwidthLoading}
              activeDevices={activeDevices}
              activeDevicesLoading={activeDevicesLoading}
              telemetry={telemetry}
              telemetryRange={telemetryRange}
              onRangeChange={(r) => setTelemetryRange(r)}
              telemetryLoading={telemetryLoading}
              containers={containers}
              dockerAvailable={dockerAvailable}
              dockerError={dockerError}
              onNavigate={setActiveTab}
              onOpenContainerLogs={(c) => setLogContainer(c)}
            />
          )}
          {activeTab === 'bandwidth' && (
            <BandwidthPage
              livePaused={livePaused}
              liveDevices={bandwidth?.devices || []}
              onNavigate={setActiveTab}
            />
          )}
          {activeTab === 'activity' && (
            <ActiveServicesPage
              livePaused={livePaused}
              onNavigate={setActiveTab}
              initialSearch={pendingActivitySearch}
              onClearInitialSearch={() => setPendingActivitySearch('')}
            />
          )}
          {activeTab === 'devices' && (
            <DevicesPage
              onCountChange={refreshOverview}
              bandwidthDevices={bandwidth?.devices || []}
              activeDevices={activeDevices}
              initialSelectedId={pendingDeviceId}
              onClearInitialSelected={() => setPendingDeviceId(null)}
              onManageBlocking={(devId) => {
                setPendingBlockingDeviceId(devId)
                setActiveTab('blocking')
              }}
            />
          )}
          {activeTab === 'blocking' && (
            <ContentBlockingPage
              initialDeviceId={pendingBlockingDeviceId}
              onClearInitialDevice={() => setPendingBlockingDeviceId(null)}
              onNavigate={setActiveTab}
            />
          )}
          {activeTab === 'settings' && <EventsSettingsPage onEventsChanged={refreshOverview} />}
        </main>
      </div>

      <ContainerLogDrawer container={logContainer} onClose={() => setLogContainer(null)} />

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        devices={paletteDevices}
        containers={containers}
        activeDevices={activeDevices}
        onNavigate={setActiveTab}
        onOpenDevice={(id) => {
          setActiveTab('devices')
          setPendingDeviceId(id)
        }}
        onOpenContainerLogs={(c) => setLogContainer(c)}
        onSearchActivity={(q) => {
          setActiveTab('activity')
          setPendingActivitySearch(q)
        }}
        onQuickAction={handleQuickAction}
      />

      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
      />
    </div>
  )
}
export default App
