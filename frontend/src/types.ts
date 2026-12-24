export type TransportMode = 'serial' | 'tcp' | 'ble'
export type ActionType = 'shell' | 'homeassistant' | 'template' | 'builtin' | 'plugin'
export type TabId = 'dashboard' | 'messages' | 'map' | 'settings'
export type SettingsSection =
  | 'radio'
  | 'ha'
  | 'cmd_list'
  | 'clients'
  | 'roles'
  | 'plugins'
  | 'rules'
  | 'traffic'
  | 'alerts'
  | 'logs'
  | 'backup'
export type AccessSubTab = 'commands' | 'roles' | 'clients' | 'plugins'

export interface AuthMe {
  authenticated: boolean
  user: string
  name: string
  groups: string[]
  email: string
  source: string
}

export interface RadioSelfInfo {
  name: string
  public_key: string
  pubkey_prefix: string
  adv_type?: number
  adv_lat?: number | null
  adv_lon?: number | null
  radio_freq?: number | null
  radio_bw?: number | null
  radio_sf?: number | null
  radio_cr?: number | null
  tx_power?: number | null
  max_tx_power?: number | null
  battery_mv?: number | null
  firmware?: string
}

export interface RadioStats {
  battery_mv?: number | null
  updated_at?: number
  core?: Record<string, number>
  radio?: {
    noise_floor?: number
    last_rssi?: number
    last_snr?: number
    tx_air_secs?: number
    rx_air_secs?: number
  }
  packets?: {
    recv?: number
    sent?: number
    recv_errors?: number
  }
}

export interface RadioStatus {
  mode: TransportMode
  connected: boolean
  endpoint: string
  port: string | null
  baudrate: number | null
  tcp_host: string | null
  tcp_port: number | null
  ble_address: string | null
  last_error: string | null
  uptime_seconds: number
  self_info: RadioSelfInfo | null
  radio_stats?: RadioStats
}

export interface TrafficLane {
  lane: 'direct' | 'messages' | 'flood'
  available: number
  available_whole: number
  capacity: number
  refill_seconds: number
  per_hour: number
  next_credit_seconds: number
  consumed_total: number
  rejected_total: number
}

export interface TrafficStatus {
  enabled: boolean
  mode: 'governed' | 'unrestricted'
  min_tx_interval_ms: number
  dedupe_seconds: number
  lanes: {
    direct: TrafficLane
    messages: TrafficLane
    flood: TrafficLane
  }
}

export interface GatewaySettings {
  transport_mode: TransportMode
  serial_port: string
  serial_baudrate: number
  tcp_host: string
  tcp_port: number
  ble_address: string
  ble_pin_set: boolean
  auto_connect: boolean
  auto_sync_clock: boolean
  stats_poll_seconds: number
  node_retention_days: number
  confirmation_timeout_seconds: number
  alert_token_set: boolean
  command_prefix: string
  unknown_sender_policy: 'ignore' | 'reply'
  unknown_sender_reply: string
  reply_on_unauthorized: boolean
  unauthorized_reply: string
  reply_on_unknown_command: boolean
  max_reply_bytes: number
  max_reply_chunks: number
  chunk_delay_ms: number
  use_retry_delivery: boolean
  ha_url: string
  ha_token_set: boolean
  ha_verify_ssl: boolean
  ha_timeout_seconds: number
  traffic_policy_enabled: boolean
  traffic_direct_burst: number
  traffic_direct_refill_seconds: number
  traffic_messages_burst: number
  traffic_messages_refill_seconds: number
  traffic_flood_burst: number
  traffic_flood_refill_seconds: number
  traffic_min_tx_interval_ms: number
  traffic_dedupe_seconds: number
  traffic_max_retry_attempts: number
  traffic_max_flood_retries: number
}

export interface SummaryCounts {
  clients_total: number
  clients_enabled: number
  roles_total: number
  commands_total: number
  commands_enabled: number
  logs_total: number
  messages_total: number
  nodes_total: number
}

export interface GatewayStatusResponse {
  radio: RadioStatus
  traffic: TrafficStatus
  counts: SummaryCounts
  settings: GatewaySettings
  builtins: Record<string, string>
  ha_actions: Record<string, { label: string; domain: string; service: string }>
  plugins_summary: { handler_count: number; error_count: number }
}

export interface RoleRef {
  id: number
  name: string
}

export interface Role {
  id: number
  name: string
  description: string
  command_ids: number[]
  commands: RoleRef[]
  client_count: number
  clients: RoleRef[]
  created_at: string
  updated_at: string
}

export interface Client {
  id: number
  name: string
  public_key: string
  pubkey_prefix: string
  enabled: boolean
  notes: string
  last_seen_at: string | null
  last_snr: number | null
  role_ids: number[]
  roles: RoleRef[]
  allowed_commands: string[]
  created_at: string
  updated_at: string
}

export interface CommandItem {
  id: number
  name: string
  description: string
  enabled: boolean
  action_type: ActionType
  config: Record<string, unknown>
  cooldown_seconds: number
  reply_enabled: boolean
  requires_confirmation: boolean
  arg_validation_regex: string
  arg_allowed_values: string
  role_ids: number[]
  roles: RoleRef[]
  created_at: string
  updated_at: string
}

export interface PluginHandler {
  id: string
  module: string
  name: string
  description: string
  is_async: boolean
  file: string
}

export interface PluginFileInfo {
  name: string
  size_bytes: number
  handlers: PluginHandler[]
}

export interface PluginsInfo {
  plugins_dir: string
  handlers: PluginHandler[]
  files: PluginFileInfo[]
  errors: { file: string; error: string; traceback: string }[]
}

export interface AuditLog {
  id: number
  timestamp: string
  direction: string
  sender_key: string | null
  sender_name: string | null
  client_id: number | null
  raw_text: string | null
  command_name: string | null
  args: string | null
  status: string
  reply_text: string | null
  duration_ms: number | null
  snr: number | null
  path_len: number | null
  meta: Record<string, unknown> | null
}

export interface MessageRepeat {
  timestamp: string
  hops: string[]
  hop_names?: string[]
  path_len: number
  snr: number | null
  rssi: number | null
  route_type: string
  pkt_hash?: number | null
}

export interface ChatMessage {
  id: number
  timestamp: string
  kind: 'channel' | 'dm'
  direction: 'inbound' | 'outbound'
  channel_idx: number | null
  channel_name: string | null
  peer_key: string | null
  peer_prefix: string | null
  sender_name: string
  text: string
  snr: number | null
  path_len: number | null
  is_command: boolean
  command_status: string | null
  reply_to_msg_id?: number | null
  repeat_count?: number
  repeats?: MessageRepeat[]
  acked?: boolean | null
}

export interface ChannelSummary {
  channel_idx: number
  name: string
  message_count: number
  last_message: string | null
  last_sender: string | null
  last_timestamp: string | null
}

export interface DmSummary {
  peer_key: string
  peer_prefix: string
  name: string
  registered: boolean
  client_id: number | null
  enabled: boolean
  roles: string[]
  last_snr: number | null
  message_count: number
  last_message: string | null
  last_direction: string | null
  last_timestamp: string | null
}

export interface ConversationsResponse {
  channels: ChannelSummary[]
  dms: DmSummary[]
}

export interface DiscoveredNode {
  public_key: string
  pubkey_prefix: string
  name: string
  node_type: number
  node_type_name: 'gateway' | 'chat' | 'repeater' | 'room_server' | 'sensor' | 'unknown'
  lat: number | null
  lon: number | null
  has_location: boolean
  is_radio_contact: boolean
  is_allowed_client: boolean
  is_contact: boolean
  client_id: number | null
  client_roles: string[]
  out_path: string
  out_path_len: number
  out_path_hash_mode: number
  last_snr: number | null
  last_rssi: number | null
  last_advert_ts: number | null
  last_seen_at: string
  advert_count: number
  source: string
}

export interface SelfMapNode {
  public_key: string
  pubkey_prefix: string
  name: string
  node_type: number
  node_type_name: 'gateway'
  lat: number | null
  lon: number | null
  has_location: boolean
  connected: boolean
  radio_freq?: number | null
  radio_sf?: number | null
  tx_power?: number | null
}

export interface RfTrafficStats {
  total_rx: number
  packets_1m: number
  packets_5m: number
  packets_15m: number
  flood_rx: number
  direct_rx: number
  by_type: Record<string, number>
  last_snr: number | null
  last_rssi: number | null
  activity_level: 'idle' | 'quiet' | 'moderate' | 'high'
}

export interface RfPacket {
  id: number
  timestamp: string
  recv_time: number
  route_type: string
  payload_type: string
  snr: number | null
  rssi: number | null
  path_len: number
  path_hash_size: number
  path: string
  hops: string[]
  payload_length: number
  origin_key: string | null
  origin_prefix: string | null
  origin_name: string | null
  origin_type: number | null
  channel_name: string | null
}

export interface MapStateResponse {
  self_node: SelfMapNode | null
  nodes: DiscoveredNode[]
  rf_traffic: RfTrafficStats
  recent_packets: RfPacket[]
  traffic_policy: TrafficStatus
}

export interface SerialPortInfo {
  device: string
  by_id: string | null
  recommended_path: string
  description: string
  manufacturer: string
  product: string
}

export interface BleDeviceInfo {
  address: string
  name: string
  rssi: number | null
  is_meshcore: boolean
  has_uart_service: boolean
}

export interface HaEntity {
  entity_id: string
  domain: string
  state: string
  friendly_name: string
  unit: string
  attribute_keys: string[]
}

export interface RadioContact {
  public_key: string
  pubkey_prefix: string
  adv_name: string
  type: number
  out_path_len: number
  last_advert: number | null
  source: string
  registered: boolean
  client_id: number | null
  client_name: string | null
}
