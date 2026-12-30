export type TabId = 'overview' | 'bandwidth' | 'activity' | 'devices' | 'blocking' | 'settings'

export interface AdGuardStatus {
  state: 'initializing' | 'connected' | 'auth_required' | 'unreachable' | 'unconfigured' | 'error'
  message: string
  last_poll: number | null
  last_success: number | null
  url: string
}

export interface TargetLatest {
  target_id: number
  name: string
  target: string
  probe_type: 'icmp' | 'http' | 'tcp'
  role: 'gateway' | 'isp' | 'service'
  ts: number | null
  latency_ms: number | null
  jitter_ms: number | null
  packet_loss_pct: number | null
  is_up: number | null
  error: string | null
  uptime_7d_pct?: number | null
  samples_7d?: number
}

export type RouterProviderId = 'miwifi' | 'openwrt' | 'mikrotik' | 'asuswrt' | 'snmp' | 'none'

export interface RouterCapabilities {
  wan_speed: boolean
  per_device_bandwidth: boolean
  wifi_signal: boolean
  device_names: boolean
  device_pause: boolean
  wan_info: boolean
}

export interface RouterProviderMeta {
  id: RouterProviderId
  name: string
  description: string
  capabilities: RouterCapabilities
  fields: string[]
}

export interface RouterStatus {
  state: 'unconfigured' | 'connected' | 'auth_required' | 'unreachable' | 'disabled' | 'error'
  provider?: string
  provider_name?: string
  capabilities?: RouterCapabilities
  message: string
  url: string
  last_success: number | null
}

export interface BandwidthNetwork {
  down_bps: number
  up_bps: number
  capacity_mbps: number
  router_down_bytes: number
  router_up_bytes: number
  today_down_bytes: number
  today_up_bytes: number
}

export interface BandwidthPoint {
  ts: number
  down_bps: number
  up_bps: number
}

export interface DeviceBandwidth {
  mac: string
  ip: string
  name: string
  down_bps: number
  up_bps: number
  router_down_bytes: number
  router_up_bytes: number
  today_down_bytes: number
  today_up_bytes: number
  total_bytes: number
  share_pct: number
  online: boolean
  conn_type?: 'ethernet' | 'wifi_2g' | 'wifi_5g' | 'wifi_guest' | ''
  signal?: number | null
  wan_allowed?: boolean
  dns_bypass?: boolean
  dns_bypass_reason?: string
}

export interface BandwidthResponse {
  range: string
  ts: number
  source: string
  router_status: RouterStatus
  network: BandwidthNetwork
  series: BandwidthPoint[]
  devices: DeviceBandwidth[]
}

export type UsageSlab = 'session' | '1h' | '3h' | '6h' | '12h' | '1d' | '1w' | '1m' | 'custom'

export interface UsageBucket {
  ts: number
  down_bytes: number
  up_bytes: number
  peak_down_bps: number
  peak_up_bps: number
}

export interface UsageDevice {
  mac: string
  ip: string
  name: string
  down_bytes: number
  up_bytes: number
  total_bytes: number
  share_pct: number
  down_bps: number
  up_bps: number
  online: boolean
}

export interface BandwidthUsageResponse {
  slab: UsageSlab
  label: string
  start_ts: number
  end_ts: number
  bucket_sec: number
  source: string
  router_status: RouterStatus
  session_uptime_sec: number
  network: {
    down_bytes: number
    up_bytes: number
    total_bytes: number
    avg_down_bps: number
    avg_up_bps: number
    peak_down_bps: number
    peak_up_bps: number
  }
  buckets: UsageBucket[]
  devices: UsageDevice[]
}

export interface IspInfo {
  isp_name: string
  asn: string
  public_ip: string
  wan_ip: string
  wan_type: string
  ipv6_addr: string
  is_cgnat: boolean
  city: string
  country: string
  link_up: boolean
  router_uptime_sec: number
  session_uptime_sec: number
  connected_since: number | null
  uptime_source: 'router' | 'tracked'
  last_checked: number | null
  error: string
}

export interface OverviewData {
  ts: number
  network_down: boolean
  network_down_source: string
  devices: {
    total: number
    online: number
    unknown: number
  }
  dns: {
    queries: number
    blocked: number
    blocked_pct: number
    avg_ms: number
  }
  adguard: AdGuardStatus
  targets: TargetLatest[]
  docker: {
    available: boolean
    error: string
    total: number
    running: number
    issues: number
  }
  bandwidth?: {
    source: string
    router_status: RouterStatus
    down_bps: number
    up_bps: number
    capacity_mbps: number
    today_total_bytes: number
    router_total_bytes: number
  }
  isp?: IspInfo
  host?: HostVitals
  speedtest?: SpeedtestResult | null
  dns_bypass_count?: number
  unread_events: number
}

export interface HostVitals {
  ts: number
  cpu_pct: number
  cpu_cores: number
  loadavg: number[]
  uptime_sec: number
  cpu_temp_c: number | null
  zones: Array<{ name: string; temp_c: number }>
  mem_total_gb: number
  mem_used_gb: number
  mem_pct: number
  disk_total_gb: number
  disk_used_gb: number
  disk_free_gb: number
  disk_pct: number
  ac_online: boolean | null
  has_battery: boolean
  battery_pct: number | null
  battery_status: string
}

export interface SpeedtestResult {
  id: number
  remote_id: number
  ts: number
  download_mbps: number
  upload_mbps: number
  ping_ms: number
  server_name: string
  server_host: string
  result_url: string
  failed: number
  scheduled: number
}

export interface SpeedtestStatus {
  state: string
  message: string
  url: string
  last_poll: number | null
  last_success: number | null
}

export interface SpeedtestResponse {
  status: SpeedtestStatus
  latest: SpeedtestResult | null
  results: SpeedtestResult[]
  capacity_mbps: number
}

export interface DeviceTimelineHour {
  hour_ts: number
  down_bytes: number
  up_bytes: number
  total_bytes: number
  top_services: Array<{ service_name: string; hits: number }>
}

export interface DeviceControls {
  wan_allowed: boolean
  can_pause: boolean
  pause_supported?: boolean
  protected: boolean
  blocked_services: string[]
  parental_enabled?: boolean
  safe_search_enabled?: boolean
  adguard_connected: boolean
}

export interface AdGuardServiceItem {
  id: string
  name: string
}

export interface BlockCategory {
  id: string
  name: string
  description: string
  services: string[]
}

export interface BlockedWebsiteItem {
  id: number
  domain: string
  scope: 'global' | 'device'
  device_ip: string
  device_name: string
  reason: string
  created_at: number
}

export interface BlockPageConfig {
  title: string
  message: string
  footer: string
  accent: 'red' | 'amber' | 'blue' | 'neutral'
  show_domain: boolean
  ip: string
  ipv6?: string
}

export interface GlobalBlockingPolicy {
  adguard_connected: boolean
  parental_enabled: boolean
  nsfw_list_enabled: boolean
  nsfw_list_rules_count: number
  safe_search_enabled: boolean
  blocked_services: string[]
  blocking_mode: string
  blocking_ipv4: string
  blocking_ipv6: string
}

export interface DeviceBlockingPolicy {
  exists: boolean
  name: string
  parental_enabled: boolean
  safe_search_enabled: boolean
  blocked_services: string[]
  use_global_settings: boolean
  use_global_blocked_services: boolean
  adguard_connected: boolean
}

export interface HomelabExemptionStatus {
  adguard_connected: boolean
  protected: boolean
  client_name: string
  current_ids: string[]
  expected_ids: string[]
  missing_ids: string[]
  issues: string[]
  use_global_settings: boolean
  filtering_enabled: boolean
  use_global_blocked_services: boolean
  custom_ips: string
}

export interface BlockingDiagnostics {
  ipv6_dns_bypass: boolean
  ipv6_nameservers: string[]
  adguard_bridge_mode: boolean
  adguard_protection_enabled: boolean
  adguard_filtering_enabled: boolean
  router_url: string
  host_lan_ip: string
}

export interface BlockingOverviewResponse {
  global: GlobalBlockingPolicy
  categories: BlockCategory[]
  all_services: AdGuardServiceItem[]
  blocked_websites: BlockedWebsiteItem[]
  block_page: BlockPageConfig
  homelab_exemption: HomelabExemptionStatus
  diagnostics?: BlockingDiagnostics
}

export interface TelemetryTarget {
  id: number
  name: string
  target: string
  probe_type: 'icmp' | 'http' | 'tcp'
  role: 'gateway' | 'isp' | 'service'
  enabled?: number
  uptime_7d_pct?: number | null
  samples_7d?: number
}

export interface TelemetryPoint {
  ts: number
  latency_ms: number | null
  jitter_ms: number | null
  packet_loss_pct: number
  is_up: number
}

export interface TelemetryResponse {
  range: string
  since: number
  targets: TelemetryTarget[]
  series: Record<string, TelemetryPoint[]>
}

export interface ContainerInfo {
  id: string
  name: string
  image: string
  state: string
  status: string
  cpu_pct: number
  mem_mb: number
  mem_limit_mb: number
  created: number
}

export interface DeviceInfo {
  id: number
  ip: string
  mac: string
  hostname: string
  vendor: string
  custom_name: string
  icon: string
  tag: string
  static_ip_label: string
  is_known: number
  is_online: number
  missed_scans: number
  first_seen: number
  last_seen: number
  queries_1h?: number
  conn_type?: 'ethernet' | 'wifi_2g' | 'wifi_5g' | 'wifi_guest' | ''
  signal?: number | null
  wan_allowed?: boolean
  dns_bypass?: boolean
  dns_bypass_reason?: string
}

export interface ActivityItem {
  id: number
  ts: number
  client_ip: string
  device_id: number | null
  device_name: string
  domain: string
  service_name: string
  category: string
  status: 'allowed' | 'blocked'
  reason: string
  query_type: string
  hits: number
}

export interface ActivitySummary {
  total_hits: number
  allowed_hits: number
  blocked_hits: number
}

export interface DomainAccessEntry {
  domain: string
  service_name: string
  category: string
  hits: number
  last_ts: number
  is_live: boolean
  tier?: number
}

export interface ActiveServiceEntry {
  service_name: string
  category: string
  hits: number
  last_ts: number
  is_live: boolean
  tier: number
  background: boolean
  top_domain?: string
  domains?: Array<{ domain: string; hits: number; last_ts: number; is_live: boolean }>
}

export interface DeviceActiveServices {
  client_ip: string
  device_id: number | null
  mac: string
  device_name: string
  tag: string
  icon: string
  is_online: boolean
  down_bps: number
  up_bps: number
  total_hits: number
  blocked_hits: number
  last_ts: number
  is_live: boolean
  has_live_primary: boolean
  last_domain?: string
  last_domain_ts?: number
  last_domain_service?: string
  recent_domains?: DomainAccessEntry[]
  services: ActiveServiceEntry[]
}

export interface ActiveByDeviceResponse {
  window: number
  ts: number
  adguard: AdGuardStatus
  devices: DeviceActiveServices[]
}

export interface ServiceRule {
  id: number
  pattern: string
  service_name: string
  category: string
  enabled: number
}

export interface EventItem {
  id: number
  ts: number
  severity: 'critical' | 'warning' | 'info'
  source: string
  title: string
  detail: string
  suppressed_by: string
  acknowledged: number
  dismissed: number
}

export interface SettingsMap {
  adguard_url: string
  adguard_user: string
  adguard_pass: string
  adguard_has_pass?: boolean
  router_provider?: string
  router_url: string
  router_username?: string
  router_password: string
  router_has_pass?: boolean
  router_wan_iface?: string
  router_snmp_community?: string
  router_has_community?: boolean
  wan_capacity_mbps: string
  speedtest_url?: string
  speedtest_token?: string
  speedtest_has_token?: boolean
  daily_device_quota_gb?: string
  sustained_speed_mbps?: string
  sustained_speed_minutes?: string
  alert_failure_threshold: string
  discovery_interval_sec: string
  ping_interval_sec: string
  metrics_retention_days: string
  lan_subnet: string
  gateway_ip: string
}
