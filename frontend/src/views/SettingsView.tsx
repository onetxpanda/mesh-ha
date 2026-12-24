import React, { useEffect, useRef, useState } from 'react'
import {
  AlertTriangle,
  Bell,
  Bluetooth,
  CheckCircle2,
  ChevronRight,
  Clock,
  Code2,
  Copy,
  Database,
  Download,
  Gauge,
  Home,
  KeyRound,
  Loader2,
  Plug,
  QrCode,
  Radio,
  RefreshCw,
  RotateCcw,
  Save,
  ScrollText,
  Send,
  Shield,
  Sliders,
  Terminal,
  Trash2,
  Unplug,
  Upload,
  Usb,
  Users,
  Wifi,
  Zap,
} from 'lucide-react'
import { api, copyToClipboard } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { BleDeviceInfo, SerialPortInfo, SettingsSection, TransportMode } from '../types'
import { Badge, Button, Modal, Switch, inputCls, numInputCls, pairInputCls, selectRowCls } from '../components/ui'
import { AccessView } from './AccessView'
import { LogsView } from './LogsView'

interface SettingsGroup {
  title: string
  items: {
    id: SettingsSection
    label: string
    value: string
    icon: React.ReactNode
    iconBg: string
  }[]
}

const SECTION_TITLES: Record<SettingsSection, string> = {
  radio: 'Radio',
  ha: 'Home Assistant',
  cmd_list: 'Commands',
  clients: 'Allowed Clients',
  roles: 'Roles',
  plugins: 'Plugins',
  rules: 'Reply Rules',
  traffic: 'Traffic Policy',
  alerts: 'Alert Webhook',
  logs: 'Activity Log',
  backup: 'Backup & Prune',
}

interface LoraPreset {
  id: string
  label: string
  freq: number
  bw: number
  sf: number
  cr: number
}

const LORA_PRESETS: LoraPreset[] = [
  { id: 'us_rec', label: 'USA / Canada (Recommended)', freq: 910.525, bw: 62.5, sf: 7, cr: 5 },
  { id: 'us_leg', label: 'USA / Canada (Legacy)', freq: 910.525, bw: 250, sf: 11, cr: 5 },
  { id: 'eu_nar', label: 'EU / UK (Narrow)', freq: 869.618, bw: 62.5, sf: 8, cr: 5 },
  { id: 'eu_lr', label: 'EU / UK (Long Range)', freq: 869.525, bw: 250, sf: 11, cr: 5 },
  { id: 'au_rec', label: 'Australia (Recommended)', freq: 915.8, bw: 250, sf: 10, cr: 5 },
  { id: 'au_vic', label: 'Australia (Victoria)', freq: 916.575, bw: 62.5, sf: 7, cr: 8 },
  { id: 'nz_rec', label: 'New Zealand (Recommended)', freq: 917.375, bw: 250, sf: 11, cr: 5 },
  { id: 'nz_nar', label: 'New Zealand (Narrow)', freq: 917.375, bw: 62.5, sf: 7, cr: 5 },
]

const LORA_BW_OPTIONS = [7.8, 10.4, 15.6, 20.8, 31.25, 41.7, 62.5, 125, 250, 500]

function matchLoraPreset(freq: number, bw: number, sf: number, cr: number): string {
  const hit = LORA_PRESETS.find(
    (p) => Math.abs(p.freq - freq) < 0.002 && Math.abs(p.bw - bw) < 0.1 && p.sf === sf && p.cr === cr
  )
  return hit ? hit.id : 'custom'
}

interface RadioBackupPayload {
  format?: string
  version?: number
  exported_at?: string
  device?: {
    firmware?: string
    model?: string
    public_key?: string
    transport_mode?: string
  }
  identity?: {
    name?: string
    adv_lat?: number | null
    adv_lon?: number | null
    private_key_hex?: string | null
    private_key_status?: string
  }
  radio_params?: {
    freq?: number
    bw?: number
    sf?: number
    cr?: number
    tx_power?: number
  }
  other_params?: Record<string, unknown>
  ble_pin?: string | number | null
  channels?: { channel_idx: number; name?: string; secret_hex?: string }[]
  contacts?: { public_key: string; adv_name?: string; type?: number }[]
  warnings?: string[]
}

interface RadioRestoreResult {
  ok: boolean
  applied: string[]
  skipped: string[]
  counts: { channels: number; contacts: number }
  errors: string[]
  reboot_recommended?: boolean
}

export function SettingsView() {
  const {
    settings,
    radio,
    roles,
    commands,
    clients,
    plugins,
    logs,
    settingsSection: section,
    setSettingsSection: setSection,
    settingsDetailOpen: detailOpen,
    setSettingsDetailOpen: setDetailOpen,
    setMobileHeaderAction,
    refreshAll,
    toast,
  } = useGateway()

  const [saving, setSaving] = useState(false)

  // Radio state
  const [mode, setMode] = useState<TransportMode>('serial')
  const [serialPort, setSerialPort] = useState('')
  const [baudrate, setBaudrate] = useState(115200)
  const [tcpHost, setTcpHost] = useState('')
  const [tcpPort, setTcpPort] = useState(5000)
  const [bleAddress, setBleAddress] = useState('')
  const [blePin, setBlePin] = useState('')
  const [bleClearPin, setBleClearPin] = useState(false)
  const [bleShowAll, setBleShowAll] = useState(false)
  const [autoConnect, setAutoConnect] = useState(true)
  const [autoSyncClock, setAutoSyncClock] = useState(true)
  const [useRetry, setUseRetry] = useState(true)
  const [statsPoll, setStatsPoll] = useState(120)
  const [ports, setPorts] = useState<SerialPortInfo[]>([])
  const [bleDevices, setBleDevices] = useState<BleDeviceInfo[]>([])
  const [scanning, setScanning] = useState(false)

  // Radio identity, LoRa RF & tools state (lives in Settings -> Radio)
  const [nodeName, setNodeName] = useState('')
  const [nodeLat, setNodeLat] = useState('')
  const [nodeLon, setNodeLon] = useState('')
  const [rfFreq, setRfFreq] = useState('910.525')
  const [rfBw, setRfBw] = useState(62.5)
  const [rfSf, setRfSf] = useState(7)
  const [rfCr, setRfCr] = useState(5)
  const [rfTxPower, setRfTxPower] = useState(22)
  const [newDevicePin, setNewDevicePin] = useState('')
  const [syncGatewayPin, setSyncGatewayPin] = useState(true)
  const [radioBusy, setRadioBusy] = useState<string | null>(null)
  const [confirmFloodArmed, setConfirmFloodArmed] = useState(false)
  const [confirmRebootArmed, setConfirmRebootArmed] = useState(false)
  const [qrModal, setQrModal] = useState<{
    open: boolean
    loading: boolean
    uri?: string
    advertUri?: string
    svg?: string
    err?: string
  }>({
    open: false,
    loading: false,
  })

  // Rules state
  const [prefix, setPrefix] = useState('!')
  const [unknownPolicy, setUnknownPolicy] = useState<'ignore' | 'reply'>('ignore')
  const [unknownReply, setUnknownReply] = useState('')
  const [unauthReply, setUnauthReply] = useState('')
  const [replyUnauth, setReplyUnauth] = useState(true)
  const [replyUnknownCmd, setReplyUnknownCmd] = useState(true)
  const [maxBytes, setMaxBytes] = useState(140)
  const [maxChunks, setMaxChunks] = useState(3)
  const [chunkDelay, setChunkDelay] = useState(1500)
  const [confirmTtl, setConfirmTtl] = useState(60)

  // Traffic Policy state
  const [tpEnabled, setTpEnabled] = useState(true)
  const [tpDirectBurst, setTpDirectBurst] = useState(15)
  const [tpDirectRefill, setTpDirectRefill] = useState(30)
  const [tpMsgBurst, setTpMsgBurst] = useState(8)
  const [tpMsgRefill, setTpMsgRefill] = useState(60)
  const [tpFloodBurst, setTpFloodBurst] = useState(4)
  const [tpFloodRefill, setTpFloodRefill] = useState(180)
  const [tpMinTx, setTpMinTx] = useState(1200)
  const [tpDedupe, setTpDedupe] = useState(15)
  const [tpMaxRetry, setTpMaxRetry] = useState(2)
  const [tpMaxFlood, setTpMaxFlood] = useState(1)

  // Home Assistant state
  const [haUrl, setHaUrl] = useState('')
  const [haToken, setHaToken] = useState('')
  const [haClearToken, setHaClearToken] = useState(false)
  const [haVerifySsl, setHaVerifySsl] = useState(true)
  const [haTimeout, setHaTimeout] = useState(10)

  // Alerts state
  const [generatedToken, setGeneratedToken] = useState<string | null>(null)
  const [testAlertRole, setTestAlertRole] = useState('admin')
  const [testAlertTitle, setTestAlertTitle] = useState('Test Alert')
  const [testAlertMsg, setTestAlertMsg] = useState('Hello from MeshCore Gateway')

  // Maintenance
  const [nodeRetention, setNodeRetention] = useState(30)
  const importRef = useRef<HTMLInputElement | null>(null)
  const radioBackupRef = useRef<HTMLInputElement | null>(null)
  const [radioBackupBusy, setRadioBackupBusy] = useState(false)
  const [lastRadioBackup, setLastRadioBackup] = useState<{
    filename: string
    name: string
    pkStatus: string
    channels: number
    contacts: number
    warnings: string[]
  } | null>(null)
  const [restoreModal, setRestoreModal] = useState<{
    open: boolean
    filename: string
    backup: RadioBackupPayload | null
    restoring: boolean
    result: RadioRestoreResult | null
    opts: {
      restore_private_key: boolean
      restore_identity: boolean
      restore_radio_params: boolean
      restore_other_params: boolean
      restore_pin: boolean
      sync_gateway_pin: boolean
      restore_channels: boolean
      restore_contacts: boolean
      reset_contact_paths: boolean
      sync_clock: boolean
    }
  }>({
    open: false,
    filename: '',
    backup: null,
    restoring: false,
    result: null,
    opts: {
      restore_private_key: true,
      restore_identity: true,
      restore_radio_params: true,
      restore_other_params: true,
      restore_pin: false,
      sync_gateway_pin: true,
      restore_channels: true,
      restore_contacts: true,
      reset_contact_paths: false,
      sync_clock: true,
    },
  })

  useEffect(() => {
    if (!settings) return
    setMode(settings.transport_mode)
    setSerialPort(settings.serial_port)
    setBaudrate(settings.serial_baudrate)
    setTcpHost(settings.tcp_host)
    setTcpPort(settings.tcp_port)
    setBleAddress(settings.ble_address)
    setBlePin('')
    setBleClearPin(false)
    setAutoConnect(settings.auto_connect)
    setAutoSyncClock(settings.auto_sync_clock)
    setUseRetry(settings.use_retry_delivery)
    setStatsPoll(settings.stats_poll_seconds)

    setPrefix(settings.command_prefix)
    setUnknownPolicy(settings.unknown_sender_policy)
    setUnknownReply(settings.unknown_sender_reply)
    setUnauthReply(settings.unauthorized_reply)
    setReplyUnauth(settings.reply_on_unauthorized)
    setReplyUnknownCmd(settings.reply_on_unknown_command)
    setMaxBytes(settings.max_reply_bytes)
    setMaxChunks(settings.max_reply_chunks)
    setChunkDelay(settings.chunk_delay_ms)
    setConfirmTtl(settings.confirmation_timeout_seconds)

    setTpEnabled(settings.traffic_policy_enabled)
    setTpDirectBurst(settings.traffic_direct_burst)
    setTpDirectRefill(settings.traffic_direct_refill_seconds)
    setTpMsgBurst(settings.traffic_messages_burst)
    setTpMsgRefill(settings.traffic_messages_refill_seconds)
    setTpFloodBurst(settings.traffic_flood_burst)
    setTpFloodRefill(settings.traffic_flood_refill_seconds)
    setTpMinTx(settings.traffic_min_tx_interval_ms)
    setTpDedupe(settings.traffic_dedupe_seconds)
    setTpMaxRetry(settings.traffic_max_retry_attempts)
    setTpMaxFlood(settings.traffic_max_flood_retries)

    setHaUrl(settings.ha_url)
    setHaToken('')
    setHaClearToken(false)
    setHaVerifySsl(settings.ha_verify_ssl)
    setHaTimeout(settings.ha_timeout_seconds)

    setNodeRetention(settings.node_retention_days)
  }, [settings])

  useEffect(() => {
    const info = radio?.self_info
    if (!info) return
    setNodeName(info.name || '')
    setNodeLat(info.adv_lat != null ? String(info.adv_lat) : '')
    setNodeLon(info.adv_lon != null ? String(info.adv_lon) : '')
    if (info.radio_freq != null) setRfFreq(String(info.radio_freq))
    if (info.radio_bw != null) setRfBw(Number(info.radio_bw))
    if (info.radio_sf != null) setRfSf(Number(info.radio_sf))
    if (info.radio_cr != null) setRfCr(Number(info.radio_cr))
    if (info.tx_power != null) setRfTxPower(Number(info.tx_power))
  }, [
    radio?.self_info?.name,
    radio?.self_info?.adv_lat,
    radio?.self_info?.adv_lon,
    radio?.self_info?.radio_freq,
    radio?.self_info?.radio_bw,
    radio?.self_info?.radio_sf,
    radio?.self_info?.radio_cr,
    radio?.self_info?.tx_power,
  ])

  useEffect(() => {
    if (section !== 'radio' || !detailOpen) {
      setConfirmFloodArmed(false)
      setConfirmRebootArmed(false)
    }
  }, [section, detailOpen])

  async function runRadioTool(key: string, fn: () => Promise<void>) {
    setRadioBusy(key)
    try {
      await fn()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Action failed', 'err')
    } finally {
      setRadioBusy(null)
    }
  }

  async function openContactQr() {
    setQrModal({ open: true, loading: true })
    try {
      const res = await api<{ uri: string; advert_uri?: string; qr_svg: string }>('/api/radio/contact-uri')
      setQrModal({
        open: true,
        loading: false,
        uri: res.uri,
        advertUri: res.advert_uri,
        svg: res.qr_svg,
      })
    } catch (err) {
      setQrModal({ open: true, loading: false, err: err instanceof Error ? err.message : 'Export failed' })
    }
  }

  async function saveNodeIdentity() {
    const payload: Record<string, unknown> = {}
    if (nodeName.trim()) payload.name = nodeName.trim()
    if (nodeLat.trim() && nodeLon.trim()) {
      payload.lat = Number(nodeLat)
      payload.lon = Number(nodeLon)
    }
    await runRadioTool('identity', async () => {
      await api('/api/radio/identity', { method: 'PUT', body: JSON.stringify(payload) })
      toast('Updated radio identity')
      await refreshAll()
    })
  }

  async function saveRadioParams() {
    const freqNum = Number(rfFreq)
    if (!Number.isFinite(freqNum) || freqNum < 150 || freqNum > 2500) {
      toast('Frequency must be between 150 and 2500 MHz', 'err')
      return
    }
    await runRadioTool('rf', async () => {
      await api('/api/radio/params', {
        method: 'PUT',
        body: JSON.stringify({
          freq: freqNum,
          bw: rfBw,
          sf: rfSf,
          cr: rfCr,
          tx_power: rfTxPower,
        }),
      })
      toast(`Applied ${freqNum.toFixed(3)} MHz · BW ${rfBw} kHz · SF${rfSf} · CR${rfCr}`)
      await refreshAll()
    })
  }

  async function saveDevicePin() {
    const raw = newDevicePin.trim()
    if (!/^\d+$/.test(raw)) {
      toast('Enter a 6-digit PIN (100000–999999) or 0 for dynamic', 'err')
      return
    }
    const pinNum = Number(raw)
    if (pinNum !== 0 && (pinNum < 100000 || pinNum > 999999)) {
      toast('PIN must be 100000–999999 (or 0 for dynamic)', 'err')
      return
    }
    await runRadioTool('pin', async () => {
      await api('/api/radio/pin', {
        method: 'PUT',
        body: JSON.stringify({ pin: pinNum, sync_gateway_pin: syncGatewayPin }),
      })
      setNewDevicePin('')
      toast(
        pinNum === 0
          ? 'Radio BLE PIN set to dynamic — reboot radio below to apply'
          : 'Radio BLE PIN saved to flash — reboot radio below to apply'
      )
      await refreshAll()
    })
  }

  async function savePartial(payload: Record<string, unknown>, label: string, connectAfter = false) {
    setSaving(true)
    try {
      await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) })
      if (connectAfter) {
        await api('/api/radio/connect', { method: 'POST', body: JSON.stringify({}) })
        toast(`${label} saved & connected`)
      } else {
        toast(`Saved ${label}`)
      }
      await refreshAll()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Save failed', 'err')
      await refreshAll()
    } finally {
      setSaving(false)
    }
  }

  async function scanUsb() {
    setScanning(true)
    try {
      const res = await api<{ ports: SerialPortInfo[] }>('/api/radio/ports')
      setPorts(res.ports)
      toast(`Found ${res.ports.length} USB port(s)`)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'USB scan failed', 'err')
    } finally {
      setScanning(false)
    }
  }

  async function scanBle() {
    setScanning(true)
    toast(bleShowAll ? 'Scanning all BLE devices (10s)…' : 'Scanning MeshCore BLE radios (10s)…', 'info')
    try {
      const res = await api<{ devices: BleDeviceInfo[] }>(
        `/api/radio/ble-scan?timeout=10&include_all=${bleShowAll ? 'true' : 'false'}`
      )
      setBleDevices(res.devices)
      toast(`Found ${res.devices.length} BLE device(s)`)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'BLE scan failed', 'err')
    } finally {
      setScanning(false)
    }
  }

  const groups: SettingsGroup[] = [
    {
      title: 'Connection',
      items: [
        {
          id: 'radio',
          label: 'Radio',
          value: radio?.connected ? `${radio.mode.toUpperCase()} · ${radio.self_info?.name || 'On'}` : 'Offline',
          icon: <Radio className="h-4 w-4 text-white" />,
          iconBg: radio?.connected ? 'bg-emerald-500/80' : 'bg-rose-500/80',
        },
        {
          id: 'ha',
          label: 'Home Assistant',
          value: settings?.ha_url && settings?.ha_token_set ? 'Connected' : 'Off',
          icon: <Home className="h-4 w-4 text-white" />,
          iconBg: 'bg-cyan-500/80',
        },
      ],
    },
    {
      title: 'Gateway',
      items: [
        {
          id: 'cmd_list',
          label: 'Commands',
          value: String(commands.length),
          icon: <Terminal className="h-4 w-4 text-white" />,
          iconBg: 'bg-purple-500/80',
        },
        {
          id: 'clients',
          label: 'Allowed Clients',
          value: String(clients.length),
          icon: <Users className="h-4 w-4 text-white" />,
          iconBg: 'bg-sky-500/80',
        },
        {
          id: 'roles',
          label: 'Roles',
          value: String(roles.length),
          icon: <Shield className="h-4 w-4 text-white" />,
          iconBg: 'bg-amber-500/80',
        },
        {
          id: 'plugins',
          label: 'Plugins',
          value: String(plugins.handlers.length),
          icon: <Code2 className="h-4 w-4 text-white" />,
          iconBg: 'bg-indigo-500/80',
        },
      ],
    },
    {
      title: 'System',
      items: [
        {
          id: 'rules',
          label: 'Reply Rules',
          value: `${prefix || 'bare'} · ${maxBytes}B`,
          icon: <Sliders className="h-4 w-4 text-white" />,
          iconBg: 'bg-slate-600',
        },
        {
          id: 'traffic',
          label: 'Traffic Policy',
          value: tpEnabled ? 'Governed' : 'Off',
          icon: <Gauge className="h-4 w-4 text-white" />,
          iconBg: 'bg-teal-600',
        },
        {
          id: 'alerts',
          label: 'Alert Webhook',
          value: settings?.alert_token_set ? 'Active' : 'Off',
          icon: <Bell className="h-4 w-4 text-white" />,
          iconBg: 'bg-orange-500/80',
        },
        {
          id: 'logs',
          label: 'Activity Log',
          value: String(logs.length),
          icon: <ScrollText className="h-4 w-4 text-white" />,
          iconBg: 'bg-blue-600/80',
        },
        {
          id: 'backup',
          label: 'Backup & Prune',
          value: `${nodeRetention}d`,
          icon: <Database className="h-4 w-4 text-white" />,
          iconBg: 'bg-slate-700',
        },
      ],
    },
  ]

  function selectSection(id: SettingsSection) {
    setSection(id)
    setDetailOpen(true)
  }

  function saveRadio(connectAfter: boolean) {
    const p: Record<string, unknown> = {
      transport_mode: mode,
      serial_port: serialPort.trim(),
      serial_baudrate: baudrate,
      tcp_host: tcpHost.trim(),
      tcp_port: tcpPort,
      ble_address: bleAddress.trim(),
      ble_clear_pin: bleClearPin,
      auto_connect: autoConnect,
      auto_sync_clock: autoSyncClock,
      use_retry_delivery: useRetry,
      stats_poll_seconds: statsPoll,
    }
    if (blePin.trim()) p.ble_pin = blePin.trim()
    void savePartial(p, 'Radio', connectAfter)
  }

  const detailActions =
    section === 'radio' ? (
      <>
        {radio?.connected && (
          <Button
            size="sm"
            variant="danger"
            title="Disconnect"
            onClick={async () => {
              await api('/api/radio/disconnect', { method: 'POST' })
              await refreshAll()
              toast('Radio disconnected')
            }}
          >
            <Unplug className="h-3.5 w-3.5" />
          </Button>
        )}
        <Button size="sm" disabled={saving} onClick={() => saveRadio(false)}>
          <Save className="h-3.5 w-3.5" /> Save
        </Button>
        <Button size="sm" variant="primary" disabled={saving} onClick={() => saveRadio(true)}>
          <Plug className="h-3.5 w-3.5" /> Connect
        </Button>
      </>
    ) : section === 'rules' ? (
      <Button
        size="sm"
        variant="primary"
        disabled={saving}
        onClick={() =>
          savePartial(
            {
              command_prefix: prefix,
              unknown_sender_policy: unknownPolicy,
              unknown_sender_reply: unknownReply,
              unauthorized_reply: unauthReply,
              reply_on_unauthorized: replyUnauth,
              reply_on_unknown_command: replyUnknownCmd,
              max_reply_bytes: maxBytes,
              max_reply_chunks: maxChunks,
              chunk_delay_ms: chunkDelay,
              confirmation_timeout_seconds: confirmTtl,
            },
            'Reply rules'
          )
        }
      >
        <Save className="h-3.5 w-3.5" /> Save
      </Button>
    ) : section === 'traffic' ? (
      <Button
        size="sm"
        variant="primary"
        disabled={saving}
        onClick={() =>
          savePartial(
            {
              traffic_policy_enabled: tpEnabled,
              traffic_direct_burst: tpDirectBurst,
              traffic_direct_refill_seconds: tpDirectRefill,
              traffic_messages_burst: tpMsgBurst,
              traffic_messages_refill_seconds: tpMsgRefill,
              traffic_flood_burst: tpFloodBurst,
              traffic_flood_refill_seconds: tpFloodRefill,
              traffic_min_tx_interval_ms: tpMinTx,
              traffic_dedupe_seconds: tpDedupe,
              traffic_max_retry_attempts: tpMaxRetry,
              traffic_max_flood_retries: tpMaxFlood,
            },
            'Traffic policy'
          )
        }
      >
        <Save className="h-3.5 w-3.5" /> Save
      </Button>
    ) : section === 'ha' ? (
      <>
        <Button
          size="sm"
          onClick={async () => {
            try {
              const res = await api<{ entity_count: number }>('/api/ha/test', {
                method: 'POST',
                body: JSON.stringify({
                  ha_url: haUrl.trim() || null,
                  ha_token: haToken.trim() || null,
                  ha_verify_ssl: haVerifySsl,
                }),
              })
              toast(`Connected (${res.entity_count} entities)`)
            } catch (err) {
              toast(err instanceof Error ? err.message : 'Test failed', 'err')
            }
          }}
        >
          <CheckCircle2 className="h-3.5 w-3.5" /> Test
        </Button>
        <Button
          size="sm"
          variant="primary"
          disabled={saving}
          onClick={() => {
            const p: Record<string, unknown> = {
              ha_url: haUrl.trim(),
              ha_verify_ssl: haVerifySsl,
              ha_timeout_seconds: haTimeout,
              ha_clear_token: haClearToken,
            }
            if (haToken.trim()) p.ha_token = haToken.trim()
            void savePartial(p, 'Home Assistant')
          }}
        >
          <Save className="h-3.5 w-3.5" /> Save
        </Button>
      </>
    ) : null

  // Push contextual Save/Connect buttons straight into the mobile top navigation bar
  useEffect(() => {
    if (detailOpen && detailActions) {
      setMobileHeaderAction(detailActions)
    } else if (detailOpen && !['cmd_list', 'clients', 'roles', 'plugins'].includes(section)) {
      setMobileHeaderAction(null)
    } else if (!detailOpen) {
      setMobileHeaderAction(null)
    }
    return () => setMobileHeaderAction(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    detailOpen,
    section,
    saving,
    radio?.connected,
    mode,
    serialPort,
    baudrate,
    tcpHost,
    tcpPort,
    bleAddress,
    blePin,
    bleClearPin,
    autoConnect,
    autoSyncClock,
    useRetry,
    statsPoll,
    prefix,
    unknownPolicy,
    unknownReply,
    unauthReply,
    replyUnauth,
    replyUnknownCmd,
    maxBytes,
    maxChunks,
    chunkDelay,
    confirmTtl,
    tpEnabled,
    tpDirectBurst,
    tpDirectRefill,
    tpMsgBurst,
    tpMsgRefill,
    tpFloodBurst,
    tpFloodRefill,
    tpMinTx,
    tpDedupe,
    tpMaxRetry,
    tpMaxFlood,
    haUrl,
    haToken,
    haClearToken,
    haVerifySsl,
    haTimeout,
  ])

  return (
    <div className="mx-auto w-full max-w-5xl p-3.5 sm:p-5">
      <div className="grid gap-5 md:grid-cols-12">
        {/* Master Grouped Settings List (full-width on mobile until a row is tapped; left rail on md+) */}
        <div
          key={detailOpen ? 'list-hidden' : 'list-shown'}
          className={`${detailOpen ? 'hidden md:block' : 'mc-pop-back block'} space-y-5 md:col-span-4 md:animate-none`}
        >
          {groups.map((grp) => (
            <div key={grp.title}>
              <div className="mb-1.5 px-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                {grp.title}
              </div>
              <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#101722] divide-y divide-slate-800/70">
                {grp.items.map((item) => {
                  const active = section === item.id && detailOpen
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => selectSection(item.id)}
                      className={`flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition-colors cursor-pointer ${
                        active ? 'bg-sky-500/12 text-white' : 'text-slate-200 hover:bg-slate-800/50'
                      }`}
                    >
                      <span className={`grid h-7 w-7 shrink-0 place-items-center rounded-lg ${item.iconBg}`}>
                        {item.icon}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">{item.label}</span>
                      <span className="shrink-0 truncate max-w-[110px] font-mono text-xs text-slate-400">
                        {item.value}
                      </span>
                      <ChevronRight className="h-4 w-4 shrink-0 text-slate-600" />
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>

        {/* Focused Detail Pane (slides in smoothly on mobile; crossfades on desktop) */}
        <div
          key={`${section}-${detailOpen ? 'open' : 'closed'}`}
          className={`${detailOpen ? 'mc-push-in block' : 'hidden md:block'} min-w-0 space-y-3.5 md:col-span-8`}
        >
          {/* Desktop Section Header (on mobile, Back + Title + Actions live in the unified top bar!) */}
          <div className="hidden items-center justify-between gap-2 md:flex">
            <h2 className="text-base font-semibold text-white">{SECTION_TITLES[section]}</h2>
            {detailActions && <div className="flex items-center gap-1.5">{detailActions}</div>}
          </div>

          {/* Direct Embedded Gateway Sections */}
          {section === 'cmd_list' && <AccessView embedded lockedTab="commands" />}
          {section === 'clients' && <AccessView embedded lockedTab="clients" />}
          {section === 'roles' && <AccessView embedded lockedTab="roles" />}
          {section === 'plugins' && <AccessView embedded lockedTab="plugins" />}
          {section === 'logs' && <LogsView embedded />}

          {/* RADIO */}
          {section === 'radio' && (
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-1 rounded-xl border border-slate-800 bg-[#0d131d] p-1">
                {(
                  [
                    ['serial', 'USB', <Usb key="u" className="h-3.5 w-3.5" />],
                    ['tcp', 'TCP', <Wifi key="w" className="h-3.5 w-3.5" />],
                    ['ble', 'BLE', <Bluetooth key="b" className="h-3.5 w-3.5" />],
                  ] as const
                ).map(([id, title, icon]) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setMode(id)}
                    className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold transition-all cursor-pointer ${
                      mode === id ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {icon}
                    <span>{title}</span>
                  </button>
                ))}
              </div>

              {mode === 'serial' && (
                <SettingGroup
                  title="USB Serial"
                  action={
                    <button
                      type="button"
                      onClick={scanUsb}
                      disabled={scanning}
                      className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 cursor-pointer"
                    >
                      {scanning ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                      Scan
                    </button>
                  }
                >
                  {ports.map((p) => (
                    <button
                      key={p.recommended_path}
                      type="button"
                      onClick={() => setSerialPort(p.recommended_path)}
                      className={`flex w-full items-center justify-between px-3.5 py-2.5 text-xs cursor-pointer ${
                        serialPort === p.recommended_path ? 'bg-sky-500/12 text-sky-200' : 'text-slate-300 hover:bg-slate-800/40'
                      }`}
                    >
                      <span className="truncate font-mono">{p.recommended_path}</span>
                      <span className="ml-2 shrink-0 text-slate-500">{p.product || p.description}</span>
                    </button>
                  ))}
                  <SettingField label="Serial Port">
                    <input
                      className={`${inputCls} font-mono`}
                      value={serialPort}
                      onChange={(e) => setSerialPort(e.target.value)}
                      placeholder="/dev/ttyUSB0"
                    />
                  </SettingField>
                  <SettingRow label="Baud Rate">
                    <input
                      type="number"
                      className={numInputCls}
                      value={baudrate}
                      onChange={(e) => setBaudrate(Number(e.target.value) || 115200)}
                    />
                  </SettingRow>
                </SettingGroup>
              )}

              {mode === 'tcp' && (
                <SettingGroup title="TCP / Wi-Fi">
                  <SettingField label="Host / IP">
                    <input
                      className={`${inputCls} font-mono`}
                      value={tcpHost}
                      onChange={(e) => setTcpHost(e.target.value)}
                      placeholder="192.168.1.50"
                    />
                  </SettingField>
                  <SettingRow label="Port">
                    <input
                      type="number"
                      className={numInputCls}
                      value={tcpPort}
                      onChange={(e) => setTcpPort(Number(e.target.value) || 5000)}
                    />
                  </SettingRow>
                </SettingGroup>
              )}

              {mode === 'ble' && (
                <SettingGroup
                  title="Bluetooth LE"
                  action={
                    <button
                      type="button"
                      onClick={scanBle}
                      disabled={scanning}
                      className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 cursor-pointer"
                    >
                      {scanning ? <Loader2 className="h-3 w-3 animate-spin" /> : <Bluetooth className="h-3 w-3" />}
                      {scanning ? 'Scanning…' : 'Scan'}
                    </button>
                  }
                >
                  {bleDevices.map((d) => (
                    <button
                      key={d.address}
                      type="button"
                      onClick={() => setBleAddress(d.address)}
                      className={`flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-xs cursor-pointer ${
                        bleAddress === d.address ? 'bg-sky-500/12 text-sky-200' : 'text-slate-300 hover:bg-slate-800/40'
                      }`}
                    >
                      <span className="flex min-w-0 items-center gap-1.5 truncate">
                        {d.is_meshcore && <Badge tone="sky">MC</Badge>}
                        <span className="truncate font-medium">{d.name}</span>
                        <span className="font-mono text-[10px] text-slate-500">{d.address}</span>
                      </span>
                      <span className="shrink-0 font-mono text-slate-400">{d.rssi ?? '—'}</span>
                    </button>
                  ))}
                  <SettingField label="BLE Address">
                    <input
                      className={`${inputCls} font-mono`}
                      value={bleAddress}
                      onChange={(e) => setBleAddress(e.target.value)}
                      placeholder="AA:BB:CC:DD:EE:FF (blank = auto)"
                    />
                  </SettingField>
                  <SettingField label="Pairing PIN">
                    <input
                      type="password"
                      className={`${inputCls} font-mono`}
                      value={blePin}
                      onChange={(e) => setBlePin(e.target.value)}
                      placeholder={settings?.ble_pin_set ? 'Saved (blank to keep)' : 'Optional 6-digit PIN'}
                    />
                  </SettingField>
                  <SettingRow label="Show all BLE devices">
                    <Switch checked={bleShowAll} onChange={setBleShowAll} />
                  </SettingRow>
                  {settings?.ble_pin_set && (
                    <SettingRow label="Clear saved PIN">
                      <Switch checked={bleClearPin} onChange={setBleClearPin} />
                    </SettingRow>
                  )}
                  <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                    <span className="text-xs text-slate-400">
                      Reflashed radio or changed PIN? Clear BlueZ&apos;s cached pairing first.
                    </span>
                    <Button
                      size="xs"
                      variant="danger"
                      disabled={radioBusy === 'ble_forget' || !(bleAddress.trim() || settings?.ble_address)}
                      onClick={() =>
                        void runRadioTool('ble_forget', async () => {
                          const target = bleAddress.trim() || settings?.ble_address || ''
                          const res = await api<{ address: string; removed: boolean }>('/api/radio/ble-forget', {
                            method: 'POST',
                            body: JSON.stringify({ address: target }),
                          })
                          toast(
                            res.removed
                              ? `Removed cached BLE bond for ${res.address} — tap Connect to pair fresh`
                              : `No cached BLE bond found for ${res.address}`
                          )
                          await refreshAll()
                        })
                      }
                    >
                      {radioBusy === 'ble_forget' ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="h-3.5 w-3.5" />
                      )}{' '}
                      Forget BLE Bond
                    </Button>
                  </div>
                </SettingGroup>
              )}

              <SettingGroup title="Behavior">
                <SettingRow label="Auto-connect on boot">
                  <Switch checked={autoConnect} onChange={setAutoConnect} />
                </SettingRow>
                <SettingRow label="Auto-sync clock">
                  <Switch checked={autoSyncClock} onChange={setAutoSyncClock} />
                </SettingRow>
                <SettingRow label="ACK-verified retries">
                  <Switch checked={useRetry} onChange={setUseRetry} />
                </SettingRow>
                <SettingRow label="Stats poll (sec)">
                  <input
                    type="number"
                    min={0}
                    max={3600}
                    className={numInputCls}
                    value={statsPoll}
                    onChange={(e) => setStatsPoll(Number(e.target.value) || 0)}
                  />
                </SettingRow>
              </SettingGroup>

              {radio?.connected && (
                <>
                  <SettingGroup
                    title="LoRa RF (Radio Flash)"
                    action={
                      <button
                        type="button"
                        disabled={radioBusy === 'rf'}
                        onClick={() => void saveRadioParams()}
                        className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 disabled:opacity-50 cursor-pointer"
                      >
                        <Save className="h-3 w-3" /> Apply RF
                      </button>
                    }
                  >
                    <SettingRow label="Region Preset">
                      <select
                        className={selectRowCls}
                        value={matchLoraPreset(Number(rfFreq) || 0, rfBw, rfSf, rfCr)}
                        onChange={(e) => {
                          const p = LORA_PRESETS.find((x) => x.id === e.target.value)
                          if (p) {
                            setRfFreq(String(p.freq))
                            setRfBw(p.bw)
                            setRfSf(p.sf)
                            setRfCr(p.cr)
                          }
                        }}
                      >
                        {LORA_PRESETS.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.label}
                          </option>
                        ))}
                        <option value="custom">Custom</option>
                      </select>
                    </SettingRow>
                    <SettingRow label="Frequency (MHz)">
                      <input
                        type="number"
                        step="0.001"
                        min={150}
                        max={2500}
                        className={numInputCls}
                        value={rfFreq}
                        onChange={(e) => setRfFreq(e.target.value)}
                      />
                    </SettingRow>
                    <SettingRow label="Bandwidth (kHz)">
                      <select
                        className={selectRowCls}
                        value={rfBw}
                        onChange={(e) => setRfBw(Number(e.target.value))}
                      >
                        {!LORA_BW_OPTIONS.includes(rfBw) && <option value={rfBw}>{rfBw} kHz</option>}
                        {LORA_BW_OPTIONS.map((b) => (
                          <option key={b} value={b}>
                            {b} kHz
                          </option>
                        ))}
                      </select>
                    </SettingRow>
                    <SettingRow label="Spreading Factor">
                      <select
                        className={selectRowCls}
                        value={rfSf}
                        onChange={(e) => setRfSf(Number(e.target.value))}
                      >
                        {[5, 6, 7, 8, 9, 10, 11, 12].map((s) => (
                          <option key={s} value={s}>
                            SF{s}
                          </option>
                        ))}
                      </select>
                    </SettingRow>
                    <SettingRow label="Coding Rate">
                      <select
                        className={selectRowCls}
                        value={rfCr}
                        onChange={(e) => setRfCr(Number(e.target.value))}
                      >
                        {[5, 6, 7, 8].map((c) => (
                          <option key={c} value={c}>
                            4/{c} (CR{c})
                          </option>
                        ))}
                      </select>
                    </SettingRow>
                    <SettingRow label="TX Power (dBm)">
                      <input
                        type="number"
                        min={0}
                        max={radio?.self_info?.max_tx_power || 30}
                        className={numInputCls}
                        value={rfTxPower}
                        onChange={(e) => setRfTxPower(Number(e.target.value) || 0)}
                      />
                    </SettingRow>
                  </SettingGroup>

                  <SettingGroup
                    title="Node Identity (Flash)"
                    action={
                      <button
                        type="button"
                        disabled={radioBusy === 'identity'}
                        onClick={() => void saveNodeIdentity()}
                        className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 disabled:opacity-50 cursor-pointer"
                      >
                        <Save className="h-3 w-3" /> Save Identity
                      </button>
                    }
                  >
                    <SettingField label="Node Name">
                      <input
                        className={inputCls}
                        value={nodeName}
                        onChange={(e) => setNodeName(e.target.value)}
                        maxLength={32}
                        placeholder="MeshCore-Gateway"
                      />
                    </SettingField>
                    <SettingField label="GPS Coordinates (Lat / Lon)">
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          type="number"
                          step="0.000001"
                          className={`${inputCls} font-mono`}
                          value={nodeLat}
                          onChange={(e) => setNodeLat(e.target.value)}
                          placeholder="Latitude"
                        />
                        <input
                          type="number"
                          step="0.000001"
                          className={`${inputCls} font-mono`}
                          value={nodeLon}
                          onChange={(e) => setNodeLon(e.target.value)}
                          placeholder="Longitude"
                        />
                      </div>
                    </SettingField>
                  </SettingGroup>

                  <SettingGroup
                    title="Radio BLE PIN (Flash)"
                    action={
                      <button
                        type="button"
                        disabled={radioBusy === 'pin' || !newDevicePin.trim()}
                        onClick={() => void saveDevicePin()}
                        className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 disabled:opacity-40 cursor-pointer"
                      >
                        <KeyRound className="h-3 w-3" /> Set PIN
                      </button>
                    }
                  >
                    <SettingField label="New Radio PIN">
                      <input
                        type="password"
                        inputMode="numeric"
                        maxLength={6}
                        className={`${inputCls} font-mono`}
                        value={newDevicePin}
                        onChange={(e) => setNewDevicePin(e.target.value.replace(/\D/g, '').slice(0, 6))}
                        placeholder="100000–999999 (or 0 = dynamic)"
                      />
                      <p className="text-[11px] text-slate-500">
                        Writes to companion flash — reboot the radio below for the new PIN to take effect (re-pair BLE if bonded).
                      </p>
                    </SettingField>
                    <SettingRow label="Sync gateway pairing PIN">
                      <Switch checked={syncGatewayPin} onChange={setSyncGatewayPin} />
                    </SettingRow>
                  </SettingGroup>

                  <SettingGroup title="Radio Tools">
                    <ToolActionRow
                      icon={<QrCode className="h-4 w-4 text-sky-400" />}
                      label="Share Contact QR"
                      detail="URI"
                      onClick={() => void openContactQr()}
                    />
                    <ToolActionRow
                      icon={<Clock className="h-4 w-4 text-cyan-400" />}
                      label="Sync Radio Clock"
                      disabled={radioBusy === 'clock'}
                      onClick={() =>
                        void runRadioTool('clock', async () => {
                          await api('/api/radio/sync-clock', { method: 'POST' })
                          toast('Clock synced')
                        })
                      }
                    />
                    <ToolActionRow
                      icon={<Radio className="h-4 w-4 text-emerald-400" />}
                      label="Zero-Hop Advert"
                      detail="Local"
                      disabled={radioBusy === 'adv0'}
                      onClick={() =>
                        void runRadioTool('adv0', async () => {
                          await api('/api/radio/advert?flood=false', { method: 'POST' })
                          toast('Sent zero-hop advert')
                        })
                      }
                    />
                    <ToolActionRow
                      icon={<Zap className="h-4 w-4 text-amber-400" />}
                      label={confirmFloodArmed ? 'Tap again to send Flood Advert' : 'Flood Advert'}
                      detail={confirmFloodArmed ? 'Confirm' : 'Mesh-wide'}
                      warn={confirmFloodArmed}
                      disabled={radioBusy === 'adv1'}
                      onClick={() => {
                        if (!confirmFloodArmed) {
                          setConfirmFloodArmed(true)
                          setConfirmRebootArmed(false)
                          return
                        }
                        setConfirmFloodArmed(false)
                        void runRadioTool('adv1', async () => {
                          await api('/api/radio/advert?flood=true', { method: 'POST' })
                          toast('Sent flood advert')
                        })
                      }}
                    />
                    <ToolActionRow
                      icon={<RotateCcw className="h-4 w-4 text-rose-400" />}
                      label={confirmRebootArmed ? 'Tap again to reboot radio' : 'Reboot Radio'}
                      detail={confirmRebootArmed ? 'Confirm' : 'Flash apply'}
                      warn={confirmRebootArmed}
                      disabled={radioBusy === 'reboot'}
                      onClick={() => {
                        if (!confirmRebootArmed) {
                          setConfirmRebootArmed(true)
                          setConfirmFloodArmed(false)
                          return
                        }
                        setConfirmRebootArmed(false)
                        void runRadioTool('reboot', async () => {
                          await api('/api/radio/reboot', { method: 'POST' })
                          toast('Reboot command sent — gateway will reconnect automatically')
                        })
                      }}
                    />
                  </SettingGroup>
                </>
              )}
            </div>
          )}

          {/* HOME ASSISTANT */}
          {section === 'ha' && (
            <SettingGroup title="Instance">
              <SettingField label="Base URL">
                <input
                  className={`${inputCls} font-mono`}
                  value={haUrl}
                  onChange={(e) => setHaUrl(e.target.value)}
                  placeholder="http://192.168.1.10:8123"
                />
              </SettingField>
              <SettingField label="Long-Lived Access Token">
                <input
                  type="password"
                  className={`${inputCls} font-mono`}
                  value={haToken}
                  onChange={(e) => setHaToken(e.target.value)}
                  placeholder={settings?.ha_token_set ? 'Saved (blank to keep)' : 'Paste access token'}
                />
              </SettingField>
              <SettingRow label="Timeout (sec)">
                <input
                  type="number"
                  className={numInputCls}
                  value={haTimeout}
                  onChange={(e) => setHaTimeout(Number(e.target.value) || 10)}
                />
              </SettingRow>
              <SettingRow label="Verify TLS">
                <Switch checked={haVerifySsl} onChange={setHaVerifySsl} />
              </SettingRow>
              {settings?.ha_token_set && (
                <SettingRow label="Clear saved token">
                  <Switch checked={haClearToken} onChange={setHaClearToken} />
                </SettingRow>
              )}
            </SettingGroup>
          )}

          {/* REPLY RULES */}
          {section === 'rules' && (
            <div className="space-y-4">
              <SettingGroup title="Parsing & Replies">
                <SettingRow label="Command prefix">
                  <input
                    className={numInputCls}
                    value={prefix}
                    onChange={(e) => setPrefix(e.target.value)}
                  />
                </SettingRow>
                <SettingRow label="Unknown sender">
                  <select
                    className={selectRowCls}
                    value={unknownPolicy}
                    onChange={(e) => setUnknownPolicy(e.target.value as 'ignore' | 'reply')}
                  >
                    <option value="ignore">Silent ignore</option>
                    <option value="reply">Send denial</option>
                  </select>
                </SettingRow>
                <SettingRow label="Reply on denied role">
                  <Switch checked={replyUnauth} onChange={setReplyUnauth} />
                </SettingRow>
                <SettingRow label="Reply on unknown cmd">
                  <Switch checked={replyUnknownCmd} onChange={setReplyUnknownCmd} />
                </SettingRow>
                {unknownPolicy === 'reply' && (
                  <SettingField label="Unknown sender reply">
                    <input className={inputCls} value={unknownReply} onChange={(e) => setUnknownReply(e.target.value)} />
                  </SettingField>
                )}
                {replyUnauth && (
                  <SettingField label="Denied role reply">
                    <input className={inputCls} value={unauthReply} onChange={(e) => setUnauthReply(e.target.value)} />
                  </SettingField>
                )}
              </SettingGroup>

              <SettingGroup title="LoRa Chunking">
                <SettingRow label="Max bytes / chunk">
                  <input type="number" className={numInputCls} value={maxBytes} onChange={(e) => setMaxBytes(Number(e.target.value))} />
                </SettingRow>
                <SettingRow label="Max chunks">
                  <input type="number" className={numInputCls} value={maxChunks} onChange={(e) => setMaxChunks(Number(e.target.value))} />
                </SettingRow>
                <SettingRow label="Chunk delay (ms)">
                  <input type="number" className={numInputCls} value={chunkDelay} onChange={(e) => setChunkDelay(Number(e.target.value))} />
                </SettingRow>
                <SettingRow label="Confirm TTL (sec)">
                  <input type="number" className={numInputCls} value={confirmTtl} onChange={(e) => setConfirmTtl(Number(e.target.value))} />
                </SettingRow>
              </SettingGroup>
            </div>
          )}

          {/* TRAFFIC POLICY */}
          {section === 'traffic' && (
            <div className="space-y-4">
              <SettingGroup title="Governance">
                <SettingRow label="Enforce traffic policy">
                  <Switch checked={tpEnabled} onChange={setTpEnabled} />
                </SettingRow>
                <SettingRow label="Min TX spacing (ms)">
                  <input type="number" className={numInputCls} value={tpMinTx} onChange={(e) => setTpMinTx(Number(e.target.value))} />
                </SettingRow>
                <SettingRow label="RX dedupe (sec)">
                  <input type="number" className={numInputCls} value={tpDedupe} onChange={(e) => setTpDedupe(Number(e.target.value))} />
                </SettingRow>
                <SettingRow label="DM / Flood retries">
                  <div className="flex items-center gap-1.5">
                    <input type="number" className={pairInputCls} value={tpMaxRetry} onChange={(e) => setTpMaxRetry(Number(e.target.value))} />
                    <span className="text-slate-500">/</span>
                    <input type="number" className={pairInputCls} value={tpMaxFlood} onChange={(e) => setTpMaxFlood(Number(e.target.value))} />
                  </div>
                </SettingRow>
              </SettingGroup>

              <SettingGroup
                title="Lanes (Burst / Refill sec)"
                action={
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await api('/api/traffic/reset', { method: 'POST' })
                        toast('Refilled airtime credits')
                        await refreshAll()
                      } catch (err) {
                        toast(err instanceof Error ? err.message : 'Refill failed', 'err')
                      }
                    }}
                    className="inline-flex items-center gap-1 text-xs font-medium text-sky-400 hover:text-sky-300 cursor-pointer"
                  >
                    <RotateCcw className="h-3 w-3" /> Refill Credits
                  </button>
                }
              >
                <SettingRow label="Direct (DMs)">
                  <div className="flex items-center gap-1.5">
                    <input type="number" className={pairInputCls} value={tpDirectBurst} onChange={(e) => setTpDirectBurst(Number(e.target.value))} />
                    <span className="text-slate-500">/</span>
                    <input type="number" className={pairInputCls} value={tpDirectRefill} onChange={(e) => setTpDirectRefill(Number(e.target.value))} />
                  </div>
                </SettingRow>
                <SettingRow label="Chat (Channels)">
                  <div className="flex items-center gap-1.5">
                    <input type="number" className={pairInputCls} value={tpMsgBurst} onChange={(e) => setTpMsgBurst(Number(e.target.value))} />
                    <span className="text-slate-500">/</span>
                    <input type="number" className={pairInputCls} value={tpMsgRefill} onChange={(e) => setTpMsgRefill(Number(e.target.value))} />
                  </div>
                </SettingRow>
                <SettingRow label="Flood (Adverts)">
                  <div className="flex items-center gap-1.5">
                    <input type="number" className={pairInputCls} value={tpFloodBurst} onChange={(e) => setTpFloodBurst(Number(e.target.value))} />
                    <span className="text-slate-500">/</span>
                    <input type="number" className={pairInputCls} value={tpFloodRefill} onChange={(e) => setTpFloodRefill(Number(e.target.value))} />
                  </div>
                </SettingRow>
              </SettingGroup>
            </div>
          )}

          {/* ALERTS */}
          {section === 'alerts' && (
            <div className="space-y-4">
              <SettingGroup title="Webhook Token">
                <SettingRow label="Endpoint">
                  <span className="font-mono text-xs text-slate-400">/api/alerts/send</span>
                </SettingRow>
                <div className="flex flex-wrap items-center gap-2 px-3.5 py-3">
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={async () => {
                      const res = await api<{ token: string }>('/api/alerts/generate-token', { method: 'POST' })
                      setGeneratedToken(res.token)
                      await refreshAll()
                      toast('Generated webhook token')
                    }}
                  >
                    <KeyRound className="h-3.5 w-3.5" /> {settings?.alert_token_set ? 'Rotate Token' : 'Generate Token'}
                  </Button>
                  {settings?.alert_token_set && (
                    <Button
                      size="sm"
                      variant="danger"
                      onClick={() => savePartial({ alert_clear_token: true }, 'Token revoked')}
                    >
                      Revoke
                    </Button>
                  )}
                </div>
              </SettingGroup>

              {generatedToken && (
                <pre className="overflow-x-auto rounded-2xl border border-emerald-500/35 bg-[#090d14] p-3 font-mono text-[11px] text-emerald-200">
{`Bearer ${generatedToken}

curl -X POST ${window.location.origin}/api/alerts/send \\
  -H "Authorization: Bearer ${generatedToken}" \\
  -H "Content-Type: application/json" \\
  -d '{"role":"admin","title":"UPS","message":"Power lost"}'`}
                </pre>
              )}

              <SettingGroup title="Send Test">
                <SettingRow label="Role">
                  <select className={selectRowCls} value={testAlertRole} onChange={(e) => setTestAlertRole(e.target.value)}>
                    {roles.map((r) => (
                      <option key={r.id} value={r.name}>
                        {r.name}
                      </option>
                    ))}
                  </select>
                </SettingRow>
                <SettingField label="Title">
                  <input className={inputCls} value={testAlertTitle} onChange={(e) => setTestAlertTitle(e.target.value)} />
                </SettingField>
                <SettingField label="Message">
                  <input className={inputCls} value={testAlertMsg} onChange={(e) => setTestAlertMsg(e.target.value)} />
                </SettingField>
                <div className="flex justify-end px-3.5 py-3">
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={async () => {
                      try {
                        const res = await api<{ delivered: number; failed: number }>('/api/alerts/test', {
                          method: 'POST',
                          body: JSON.stringify({ role: testAlertRole, title: testAlertTitle, message: testAlertMsg }),
                        })
                        toast(`Sent (${res.delivered} ok, ${res.failed} failed)`)
                      } catch (err) {
                        toast(err instanceof Error ? err.message : 'Alert failed', 'err')
                      }
                    }}
                  >
                    <Send className="h-3.5 w-3.5" /> Send Test
                  </Button>
                </div>
              </SettingGroup>
            </div>
          )}

          {/* BACKUP & PRUNE */}
          {section === 'backup' && (
            <div className="space-y-4">
              <SettingGroup
                title="Companion Radio Backup"
                action={
                  radio?.connected ? (
                    <Badge tone="ok">{radio.self_info?.name || 'Connected'}</Badge>
                  ) : (
                    <Badge tone="err">Radio Offline</Badge>
                  )
                }
              >
                <div className="space-y-2.5 px-3.5 py-3">
                  <p className="text-xs leading-relaxed text-slate-400">
                    Exports the companion radio&apos;s flash state: Ed25519 private key (when enabled by firmware),
                    identity, LoRa RF params, channel secrets, contacts, and synced BLE PIN. Keep this file private.
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={!radio?.connected || radioBackupBusy}
                      onClick={async () => {
                        setRadioBackupBusy(true)
                        try {
                          const data = await api<RadioBackupPayload>('/api/radio/backup?include_private_key=true')
                          const safeName = (data.identity?.name || 'radio')
                            .toLowerCase()
                            .replace(/[^a-z0-9_-]+/g, '-')
                            .replace(/^-+|-+$/g, '') || 'radio'
                          const filename = `meshcore-radio-${safeName}-${new Date().toISOString().slice(0, 10)}.json`
                          const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
                          const url = URL.createObjectURL(blob)
                          const a = document.createElement('a')
                          a.href = url
                          a.download = filename
                          a.click()
                          URL.revokeObjectURL(url)
                          const pkStatus = data.identity?.private_key_status || 'unknown'
                          setLastRadioBackup({
                            filename,
                            name: data.identity?.name || 'Companion',
                            pkStatus,
                            channels: data.channels?.length ?? 0,
                            contacts: data.contacts?.length ?? 0,
                            warnings: data.warnings || [],
                          })
                          toast(
                            pkStatus === 'ok'
                              ? `Exported full radio backup (${data.channels?.length ?? 0} ch, ${data.contacts?.length ?? 0} contacts)`
                              : `Exported radio backup (private key: ${pkStatus})`,
                            pkStatus === 'ok' ? 'ok' : 'info'
                          )
                        } catch (err) {
                          toast(err instanceof Error ? err.message : 'Radio backup failed', 'err')
                        } finally {
                          setRadioBackupBusy(false)
                        }
                      }}
                    >
                      {radioBackupBusy ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Download className="h-3.5 w-3.5" />
                      )}{' '}
                      Backup Radio
                    </Button>
                    <Button
                      size="sm"
                      disabled={!radio?.connected || radioBackupBusy}
                      onClick={() => radioBackupRef.current?.click()}
                    >
                      <Upload className="h-3.5 w-3.5" /> Restore Radio
                    </Button>
                    <input
                      ref={radioBackupRef}
                      type="file"
                      accept=".json,application/json"
                      className="hidden"
                      onChange={async (e) => {
                        const f = e.target.files?.[0]
                        if (!f) return
                        try {
                          const parsed = JSON.parse(await f.text()) as RadioBackupPayload
                          if (parsed.format && parsed.format !== 'meshcore_radio_backup') {
                            throw new Error('Selected JSON is not a MeshCore radio backup file')
                          }
                          if (!parsed.identity && !parsed.radio_params && !parsed.channels && !parsed.contacts) {
                            throw new Error('Backup file contains no recognizable radio sections')
                          }
                          const hasPk = Boolean(parsed.identity?.private_key_hex)
                          setRestoreModal({
                            open: true,
                            filename: f.name,
                            backup: parsed,
                            restoring: false,
                            result: null,
                            opts: {
                              restore_private_key: hasPk,
                              restore_identity: Boolean(parsed.identity?.name || parsed.identity?.adv_lat != null),
                              restore_radio_params: Boolean(parsed.radio_params?.freq != null),
                              restore_other_params: Boolean(
                                parsed.other_params && Object.keys(parsed.other_params).length > 0
                              ),
                              restore_pin: false,
                              sync_gateway_pin: true,
                              restore_channels: (parsed.channels?.length ?? 0) > 0,
                              restore_contacts: (parsed.contacts?.length ?? 0) > 0,
                              reset_contact_paths: false,
                              sync_clock: true,
                            },
                          })
                        } catch (err) {
                          toast(err instanceof Error ? err.message : 'Invalid radio backup JSON', 'err')
                        } finally {
                          e.target.value = ''
                        }
                      }}
                    />
                  </div>
                  {lastRadioBackup && (
                    <div
                      className={`rounded-xl border px-3 py-2 text-xs ${
                        lastRadioBackup.pkStatus === 'ok'
                          ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                          : 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-2 font-medium">
                        <span>{lastRadioBackup.filename}</span>
                        <span className="font-mono text-[11px] opacity-80">
                          key: {lastRadioBackup.pkStatus} · {lastRadioBackup.channels} ch · {lastRadioBackup.contacts}{' '}
                          contacts
                        </span>
                      </div>
                      {lastRadioBackup.warnings.length > 0 && (
                        <ul className="mt-1 list-disc pl-4 text-[11px] text-amber-200/90">
                          {lastRadioBackup.warnings.map((w, i) => (
                            <li key={i}>{w}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              </SettingGroup>

              <SettingGroup title="Gateway Configuration">
                <div className="flex flex-wrap items-center gap-2 px-3.5 py-3">
                  <Button
                    size="sm"
                    variant="primary"
                    onClick={async () => {
                      const data = await api('/api/config/export')
                      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
                      const url = URL.createObjectURL(blob)
                      const a = document.createElement('a')
                      a.href = url
                      a.download = `meshcore-gateway-backup-${new Date().toISOString().slice(0, 10)}.json`
                      a.click()
                      URL.revokeObjectURL(url)
                      toast('Exported backup JSON')
                    }}
                  >
                    <Download className="h-3.5 w-3.5" /> Export JSON
                  </Button>
                  <Button size="sm" onClick={() => importRef.current?.click()}>
                    <Upload className="h-3.5 w-3.5" /> Import JSON
                  </Button>
                  <input
                    ref={importRef}
                    type="file"
                    accept=".json,application/json"
                    className="hidden"
                    onChange={async (e) => {
                      const f = e.target.files?.[0]
                      if (!f) return
                      try {
                        const parsed = JSON.parse(await f.text())
                        const res = await api<{ imported: { roles: number; commands: number; clients: number } }>(
                          '/api/config/import',
                          { method: 'POST', body: JSON.stringify(parsed) }
                        )
                        toast(`Imported ${res.imported.roles}R · ${res.imported.commands}C · ${res.imported.clients}Cl`)
                        await refreshAll()
                      } catch (err) {
                        toast(err instanceof Error ? err.message : 'Import failed', 'err')
                      } finally {
                        e.target.value = ''
                      }
                    }}
                  />
                </div>
              </SettingGroup>

              <SettingGroup title="Map Node Retention">
                <SettingRow label="Prune after (days)">
                  <input
                    type="number"
                    min={0}
                    max={365}
                    className={numInputCls}
                    value={nodeRetention}
                    onChange={(e) => setNodeRetention(Number(e.target.value) || 0)}
                  />
                </SettingRow>
                <div className="flex items-center justify-end gap-2 px-3.5 py-3">
                  <Button size="sm" onClick={() => savePartial({ node_retention_days: nodeRetention }, 'Retention')}>
                    <Save className="h-3.5 w-3.5" /> Save
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={async () => {
                      const res = await api<{ deleted: number; days: number }>(`/api/map/prune?days=${Math.max(1, nodeRetention)}`, {
                        method: 'POST',
                      })
                      toast(`Pruned ${res.deleted} stale node(s)`)
                      await refreshAll()
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Prune Now
                  </Button>
                </div>
              </SettingGroup>
            </div>
          )}
        </div>
      </div>

      {/* Radio Restore Preview & Options Modal */}
      <Modal
        open={restoreModal.open}
        onClose={() => {
          if (!restoreModal.restoring) setRestoreModal((prev) => ({ ...prev, open: false }))
        }}
        title="Restore Companion Radio"
        subtitle={restoreModal.filename || 'Review backup contents before writing to radio flash'}
      >
        {restoreModal.backup && (
          <div className="space-y-3.5">
            <div className="rounded-xl border border-slate-800 bg-[#0b1018] p-3 text-xs space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-400">Node</span>
                <span className="font-mono font-semibold text-white">
                  {restoreModal.backup.identity?.name || 'Unnamed'}
                </span>
              </div>
              {restoreModal.backup.device?.public_key && (
                <div className="flex items-center justify-between gap-2">
                  <span className="text-slate-400">Public Key</span>
                  <span className="font-mono text-slate-300">
                    {restoreModal.backup.device.public_key.slice(0, 12)}…
                    {restoreModal.backup.device.public_key.slice(-6)}
                  </span>
                </div>
              )}
              {restoreModal.backup.radio_params?.freq != null && (
                <div className="flex items-center justify-between gap-2">
                  <span className="text-slate-400">LoRa RF</span>
                  <span className="font-mono text-slate-300">
                    {restoreModal.backup.radio_params.freq} MHz · BW {restoreModal.backup.radio_params.bw} · SF
                    {restoreModal.backup.radio_params.sf} · CR{restoreModal.backup.radio_params.cr}
                    {restoreModal.backup.radio_params.tx_power != null
                      ? ` · ${restoreModal.backup.radio_params.tx_power} dBm`
                      : ''}
                  </span>
                </div>
              )}
              <div className="flex items-center justify-between gap-2">
                <span className="text-slate-400">Contents</span>
                <span className="font-mono text-slate-300">
                  {restoreModal.backup.identity?.private_key_hex ? 'Private Key ✓' : 'No Private Key'} ·{' '}
                  {restoreModal.backup.channels?.length ?? 0} ch · {restoreModal.backup.contacts?.length ?? 0} contacts
                </span>
              </div>
            </div>

            {!restoreModal.result && (
              <div className="divide-y divide-slate-800/70 overflow-hidden rounded-xl border border-slate-800 bg-[#0d131d]">
                <SettingRow label="Private Key (Ed25519 identity)">
                  <Switch
                    checked={restoreModal.opts.restore_private_key}
                    disabled={!restoreModal.backup.identity?.private_key_hex}
                    onChange={(v) =>
                      setRestoreModal((p) => ({
                        ...p,
                        opts: { ...p.opts, restore_private_key: Boolean(p.backup?.identity?.private_key_hex) && v },
                      }))
                    }
                  />
                </SettingRow>
                <SettingRow label="Identity (Name & GPS)">
                  <Switch
                    checked={restoreModal.opts.restore_identity}
                    onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_identity: v } }))}
                  />
                </SettingRow>
                <SettingRow label="LoRa RF Parameters & TX Power">
                  <Switch
                    checked={restoreModal.opts.restore_radio_params}
                    onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_radio_params: v } }))}
                  />
                </SettingRow>
                <SettingRow label="Radio Options (Telemetry / Multi-ACK)">
                  <Switch
                    checked={restoreModal.opts.restore_other_params}
                    onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_other_params: v } }))}
                  />
                </SettingRow>
                <SettingRow label={`Channels & Secrets (${restoreModal.backup.channels?.length ?? 0})`}>
                  <Switch
                    checked={restoreModal.opts.restore_channels}
                    onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_channels: v } }))}
                  />
                </SettingRow>
                <SettingRow label={`Contacts (${restoreModal.backup.contacts?.length ?? 0})`}>
                  <Switch
                    checked={restoreModal.opts.restore_contacts}
                    onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_contacts: v } }))}
                  />
                </SettingRow>
                {restoreModal.opts.restore_contacts && (
                  <SettingRow label="Reset Contact Paths to Flood">
                    <Switch
                      checked={restoreModal.opts.reset_contact_paths}
                      onChange={(v) =>
                        setRestoreModal((p) => ({ ...p, opts: { ...p.opts, reset_contact_paths: v } }))
                      }
                    />
                  </SettingRow>
                )}
                {restoreModal.backup.ble_pin != null && String(restoreModal.backup.ble_pin).trim() !== '' && (
                  <SettingRow label={`Restore BLE PIN (${restoreModal.backup.ble_pin})`}>
                    <Switch
                      checked={restoreModal.opts.restore_pin}
                      onChange={(v) => setRestoreModal((p) => ({ ...p, opts: { ...p.opts, restore_pin: v } }))}
                    />
                  </SettingRow>
                )}
              </div>
            )}

            {restoreModal.result && (
              <div
                className={`rounded-xl border p-3 text-xs space-y-1.5 ${
                  restoreModal.result.ok
                    ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                    : 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                }`}
              >
                <div className="flex items-center gap-1.5 font-semibold">
                  {restoreModal.result.ok ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                  ) : (
                    <AlertTriangle className="h-4 w-4 text-amber-400" />
                  )}
                  <span>
                    {restoreModal.result.ok ? 'Radio restore complete' : 'Restore finished with warnings'}
                  </span>
                </div>
                <div className="font-mono text-[11px]">
                  Applied: {restoreModal.result.applied.join(', ') || 'none'} · {restoreModal.result.counts.channels}{' '}
                  ch · {restoreModal.result.counts.contacts} contacts
                </div>
                {restoreModal.result.errors.length > 0 && (
                  <ul className="list-disc pl-4 text-[11px] text-rose-200">
                    {restoreModal.result.errors.map((e, i) => (
                      <li key={i}>{e}</li>
                    ))}
                  </ul>
                )}
                {restoreModal.result.reboot_recommended && (
                  <p className="pt-1 text-[11px] text-amber-200">
                    Private key or BLE PIN was updated — reboot the radio so the changes take effect.
                  </p>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              <Button
                size="sm"
                disabled={restoreModal.restoring}
                onClick={() => setRestoreModal((p) => ({ ...p, open: false }))}
              >
                {restoreModal.result ? 'Close' : 'Cancel'}
              </Button>
              {restoreModal.result?.reboot_recommended && (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={async () => {
                    try {
                      await api('/api/radio/reboot', { method: 'POST' })
                      toast('Reboot sent to companion radio')
                      setRestoreModal((p) => ({ ...p, open: false }))
                      await refreshAll()
                    } catch (err) {
                      toast(err instanceof Error ? err.message : 'Reboot failed', 'err')
                    }
                  }}
                >
                  <RotateCcw className="h-3.5 w-3.5" /> Reboot Radio Now
                </Button>
              )}
              {!restoreModal.result && (
                <Button
                  size="sm"
                  variant="primary"
                  disabled={restoreModal.restoring}
                  onClick={async () => {
                    if (!restoreModal.backup) return
                    setRestoreModal((p) => ({ ...p, restoring: true }))
                    try {
                      const res = await api<RadioRestoreResult>('/api/radio/restore', {
                        method: 'POST',
                        body: JSON.stringify({
                          backup: restoreModal.backup,
                          ...restoreModal.opts,
                        }),
                      })
                      setRestoreModal((p) => ({ ...p, restoring: false, result: res }))
                      toast(
                        res.ok
                          ? `Restored radio (${res.counts.channels} ch, ${res.counts.contacts} contacts)`
                          : `Restored with ${res.errors.length} error(s)`,
                        res.ok ? 'ok' : 'info'
                      )
                      await refreshAll()
                    } catch (err) {
                      setRestoreModal((p) => ({ ...p, restoring: false }))
                      toast(err instanceof Error ? err.message : 'Restore failed', 'err')
                    }
                  }}
                >
                  {restoreModal.restoring ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Upload className="h-3.5 w-3.5" />
                  )}{' '}
                  Write to Radio
                </Button>
              )}
            </div>
          </div>
        )}
      </Modal>

      {/* Contact QR Modal (triggered from Settings -> Radio -> Share Contact QR) */}
      <Modal
        open={qrModal.open}
        onClose={() => setQrModal({ open: false, loading: false })}
        title="Gateway Contact QR"
        subtitle="Scan in MeshCore One to add this node"
      >
        {qrModal.loading ? (
          <p className="py-8 text-center text-sm text-slate-400">Exporting contact URI…</p>
        ) : qrModal.err ? (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-sm text-rose-200">{qrModal.err}</div>
        ) : (
          <div className="flex flex-col items-center gap-4">
            <div
              className="rounded-2xl bg-white p-3 shadow-lg"
              dangerouslySetInnerHTML={{ __html: qrModal.svg || '' }}
            />
            <input
              type="text"
              readOnly
              onFocus={(e) => e.currentTarget.select()}
              className={`${inputCls} font-mono text-xs select-all`}
              value={(qrModal.uri || '').trim()}
            />
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Button
                variant="primary"
                onClick={async () => {
                  const ok = qrModal.uri ? await copyToClipboard(qrModal.uri) : false
                  toast(ok ? 'Copied contact QR URI' : 'Clipboard copy failed', ok ? 'ok' : 'err')
                }}
              >
                <Copy className="h-3.5 w-3.5" /> Copy QR URI
              </Button>
              {qrModal.advertUri && qrModal.advertUri !== qrModal.uri && (
                <Button
                  onClick={async () => {
                    const ok = qrModal.advertUri ? await copyToClipboard(qrModal.advertUri) : false
                    toast(ok ? 'Copied clipboard advert URI' : 'Clipboard copy failed', ok ? 'ok' : 'err')
                  }}
                >
                  <Copy className="h-3.5 w-3.5" /> Copy Advert URI
                </Button>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

function ToolActionRow({
  icon,
  label,
  detail,
  warn,
  disabled,
  onClick,
}: {
  icon: React.ReactNode
  label: string
  detail?: string
  warn?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`flex min-h-[50px] w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left transition-colors disabled:opacity-50 cursor-pointer ${
        warn ? 'bg-amber-500/15 text-amber-200 hover:bg-amber-500/20' : 'text-slate-200 hover:bg-slate-800/45'
      }`}
    >
      <span className="flex min-w-0 items-center gap-2.5 text-sm font-medium">
        {icon}
        <span className="truncate">{label}</span>
      </span>
      <span className="flex shrink-0 items-center gap-1.5 text-xs text-slate-400">
        {detail && <span className={warn ? 'font-semibold text-amber-300' : 'font-mono'}>{detail}</span>}
        <ChevronRight className="h-4 w-4 text-slate-600" />
      </span>
    </button>
  )
}

function SettingGroup({
  title,
  action,
  children,
}: {
  title: string
  action?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between px-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{title}</span>
        {action}
      </div>
      <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#101722] divide-y divide-slate-800/70">
        {children}
      </div>
    </div>
  )
}

function SettingRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
      <span className="text-sm text-slate-200">{label}</span>
      <div className="flex shrink-0 items-center justify-end">{children}</div>
    </div>
  )
}

function SettingField({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5 px-3.5 py-3">
      <label className="block text-xs font-medium text-slate-400">{label}</label>
      {children}
    </div>
  )
}
