import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api, resolveUrl } from '../api'
import type {
  AccessSubTab,
  AuditLog,
  AuthMe,
  ChatMessage,
  Client,
  CommandItem,
  ConversationsResponse,
  DiscoveredNode,
  GatewaySettings,
  GatewayStatusResponse,
  MapStateResponse,
  PluginsInfo,
  RadioStatus,
  RfPacket,
  Role,
  SettingsSection,
  TabId,
  TrafficStatus,
} from '../types'

export interface ToastItem {
  id: number
  message: string
  kind: 'ok' | 'err' | 'info'
}

export interface ActiveThread {
  kind: 'channel' | 'dm'
  channel_idx: number | null
  peer_key: string | null
  peer_prefix: string | null
}

interface GatewayContextValue {
  activeTab: TabId
  setActiveTab: (tab: TabId) => void
  settingsSection: SettingsSection
  setSettingsSection: (s: SettingsSection) => void
  settingsDetailOpen: boolean
  setSettingsDetailOpen: (v: boolean) => void
  chatThreadOpen: boolean
  setChatThreadOpen: (v: boolean) => void
  mobileHeaderAction: React.ReactNode
  setMobileHeaderAction: (node: React.ReactNode) => void
  accessSubTab: AccessSubTab
  setAccessSubTab: (t: AccessSubTab) => void
  openSettings: (section: SettingsSection) => void
  loading: boolean
  backendOnline: boolean
  sseConnected: boolean
  me: AuthMe | null
  status: GatewayStatusResponse | null
  settings: GatewaySettings | null
  radio: RadioStatus | null
  traffic: TrafficStatus | null
  commands: CommandItem[]
  roles: Role[]
  clients: Client[]
  plugins: PluginsInfo
  logs: AuditLog[]
  conversations: ConversationsResponse
  mapState: MapStateResponse | null
  unreadMessages: number
  clearUnread: () => void
  activeThread: ActiveThread
  setActiveThread: (t: ActiveThread) => void
  openDmThread: (peerKey: string) => void
  latestChatEvent: ChatMessage | null
  latestRfPacket: RfPacket | null
  toasts: ToastItem[]
  toast: (message: string, kind?: 'ok' | 'err' | 'info') => void
  dismissToast: (id: number) => void
  refreshAll: () => Promise<void>
  refreshMap: () => Promise<void>
  refreshConversations: () => Promise<void>
  refreshLogs: (statusFilter?: string, search?: string) => Promise<void>
  openQuickConnect: boolean
  setOpenQuickConnect: (v: boolean) => void
  registerPrefill: { name: string; public_key: string; notes?: string } | null
  setRegisterPrefill: (v: { name: string; public_key: string; notes?: string } | null) => void
}

const GatewayContext = createContext<GatewayContextValue | null>(null)

export function GatewayProvider({ children }: { children: React.ReactNode }) {
  const [activeTab, setActiveTabState] = useState<TabId>('dashboard')
  const [settingsSection, setSettingsSection] = useState<SettingsSection>('radio')
  const [settingsDetailOpen, setSettingsDetailOpen] = useState(false)
  const [chatThreadOpen, setChatThreadOpen] = useState(false)
  const [mobileHeaderAction, setMobileHeaderAction] = useState<React.ReactNode>(null)
  const [accessSubTab, setAccessSubTab] = useState<AccessSubTab>('commands')
  const [loading, setLoading] = useState(true)
  const [backendOnline, setBackendOnline] = useState(true)
  const [sseConnected, setSseConnected] = useState(false)

  const [me, setMe] = useState<AuthMe | null>(null)
  const [status, setStatus] = useState<GatewayStatusResponse | null>(null)
  const [commands, setCommands] = useState<CommandItem[]>([])
  const [roles, setRoles] = useState<Role[]>([])
  const [clients, setClients] = useState<Client[]>([])
  const [plugins, setPlugins] = useState<PluginsInfo>({
    plugins_dir: '',
    handlers: [],
    files: [],
    errors: [],
  })
  const [logs, setLogs] = useState<AuditLog[]>([])
  const [conversations, setConversations] = useState<ConversationsResponse>({
    channels: [],
    dms: [],
  })
  const [mapState, setMapState] = useState<MapStateResponse | null>(null)
  const [unreadMessages, setUnreadMessages] = useState(0)
  const [activeThread, setActiveThread] = useState<ActiveThread>({
    kind: 'channel',
    channel_idx: 0,
    peer_key: null,
    peer_prefix: null,
  })
  const [latestChatEvent, setLatestChatEvent] = useState<ChatMessage | null>(null)
  const [latestRfPacket, setLatestRfPacket] = useState<RfPacket | null>(null)
  const [toasts, setToasts] = useState<ToastItem[]>([])
  const [registerPrefill, setRegisterPrefill] = useState<{
    name: string
    public_key: string
    notes?: string
  } | null>(null)

  const activeTabRef = useRef<TabId>(activeTab)
  activeTabRef.current = activeTab

  const toastSeq = useRef(0)
  const toast = useCallback((message: string, kind: 'ok' | 'err' | 'info' = 'ok') => {
    const id = ++toastSeq.current
    setToasts((prev) => [...prev.slice(-4), { id, message, kind }])
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 4000)
  }, [])

  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const clearUnread = useCallback(() => setUnreadMessages(0), [])

  const setActiveTab = useCallback((tab: TabId) => {
    setActiveTabState(tab)
    setMobileHeaderAction(null)
    if (tab === 'messages') {
      setUnreadMessages(0)
      setChatThreadOpen(false)
    }
    if (tab === 'settings') setSettingsDetailOpen(false)
  }, [])

  const openSettings = useCallback((section: SettingsSection) => {
    setSettingsSection(section)
    setSettingsDetailOpen(true)
    setActiveTabState('settings')
  }, [])

  const setOpenQuickConnect = useCallback(
    (v: boolean) => {
      if (v) openSettings('radio')
    },
    [openSettings]
  )

  const openDmThread = useCallback((peerKey: string) => {
    const clean = peerKey.trim().toLowerCase()
    setActiveThread({
      kind: 'dm',
      channel_idx: null,
      peer_key: clean,
      peer_prefix: clean.slice(0, 12),
    })
    setActiveTabState('messages')
    setChatThreadOpen(true)
    setUnreadMessages(0)
  }, [])

  const refreshConversations = useCallback(async () => {
    try {
      const convs = await api<ConversationsResponse>('/api/messages/conversations')
      setConversations(convs)
    } catch {
      /* ignore transient */
    }
  }, [])

  const refreshMap = useCallback(async () => {
    try {
      const ms = await api<MapStateResponse>('/api/map/nodes')
      setMapState(ms)
    } catch {
      /* ignore transient */
    }
  }, [])

  const refreshLogs = useCallback(async (statusFilter = '', search = '') => {
    const params = new URLSearchParams({ limit: '200' })
    if (statusFilter) params.set('status', statusFilter)
    if (search.trim()) params.set('search', search.trim())
    const res = await api<{ logs: AuditLog[] }>(`/api/logs?${params}`)
    setLogs(res.logs)
  }, [])

  const refreshAll = useCallback(async () => {
    try {
      const [meRes, statusRes, cmdsRes, rolesRes, clientsRes, pluginsRes, logsRes, convsRes, mapRes] =
        await Promise.all([
          api<AuthMe>('/api/me'),
          api<GatewayStatusResponse>('/api/status'),
          api<{ commands: CommandItem[] }>('/api/commands'),
          api<{ roles: Role[] }>('/api/roles'),
          api<{ clients: Client[] }>('/api/clients'),
          api<PluginsInfo>('/api/plugins'),
          api<{ logs: AuditLog[] }>('/api/logs?limit=150'),
          api<ConversationsResponse>('/api/messages/conversations'),
          api<MapStateResponse>('/api/map/nodes'),
        ])
      setMe(meRes)
      setStatus(statusRes)
      setCommands(cmdsRes.commands)
      setRoles(rolesRes.roles)
      setClients(clientsRes.clients)
      setPlugins(pluginsRes)
      setLogs(logsRes.logs)
      setConversations(convsRes)
      setMapState(mapRes)
      setBackendOnline(true)
    } catch (err) {
      setBackendOnline(false)
      toast(err instanceof Error ? err.message : 'Failed loading gateway state', 'err')
    } finally {
      setLoading(false)
    }
  }, [toast])

  // Lightweight status poll (independent safety net if SSE stalls or backend restarts)
  const pollStatus = useCallback(async () => {
    try {
      const statusRes = await api<GatewayStatusResponse>('/api/status')
      setStatus(statusRes)
      setBackendOnline(true)
      return true
    } catch {
      setBackendOnline(false)
      return false
    }
  }, [])

  useEffect(() => {
    void refreshAll()
  }, [refreshAll])

  // Self-healing SSE with named ping watchdog + 502-safe reconnect + visibility/online resync + 15s status safety-net poll
  useEffect(() => {
    let closed = false
    let es: EventSource | null = null
    let reconnectTimer: number | null = null
    let backoffMs = 2000
    let lastEventAt = Date.now()
    let hadDisconnect = false

    const clearReconnectTimer = () => {
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer)
        reconnectTimer = null
      }
    }

    const touch = () => {
      lastEventAt = Date.now()
      setBackendOnline(true)
    }

    const scheduleReconnect = () => {
      if (closed || reconnectTimer !== null) return
      const wait = backoffMs
      backoffMs = Math.min(15000, backoffMs * 2)
      reconnectTimer = window.setTimeout(() => {
        reconnectTimer = null
        connectStream()
      }, wait)
    }

    const dropStream = () => {
      hadDisconnect = true
      setSseConnected(false)
      if (es) {
        es.close()
        es = null
      }
      void pollStatus()
      scheduleReconnect()
    }

    const connectStream = () => {
      if (closed) return
      clearReconnectTimer()
      if (es) {
        es.close()
        es = null
      }
      lastEventAt = Date.now()
      const stream = new EventSource(resolveUrl('/api/events'))
      es = stream

      stream.addEventListener('hello', (e) => {
        touch()
        backoffMs = 2000
        setSseConnected(true)
        const needsFullResync = hadDisconnect
        hadDisconnect = false
        try {
          const data = JSON.parse((e as MessageEvent).data)
          setStatus((prev) =>
            prev
              ? {
                  ...prev,
                  radio: data.radio ?? prev.radio,
                  traffic: data.traffic ?? prev.traffic,
                  counts: data.counts ?? prev.counts,
                }
              : prev
          )
        } catch {
          /* noop */
        }
        if (needsFullResync) {
          void refreshAll()
        }
      })

      stream.addEventListener('ping', (e) => {
        touch()
        setSseConnected(true)
        try {
          const data = JSON.parse((e as MessageEvent).data)
          if (typeof data.radio_connected === 'boolean') {
            setStatus((prev) => {
              if (!prev) return prev
              if (prev.radio.connected !== data.radio_connected) {
                void pollStatus()
              }
              return prev
            })
          }
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('radio_status', (e) => {
        touch()
        try {
          const radio: RadioStatus = JSON.parse((e as MessageEvent).data)
          setStatus((prev) => (prev ? { ...prev, radio } : prev))
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('traffic_status', (e) => {
        touch()
        try {
          const traffic: TrafficStatus = JSON.parse((e as MessageEvent).data)
          setStatus((prev) => (prev ? { ...prev, traffic } : prev))
          setMapState((prev) => (prev ? { ...prev, traffic_policy: traffic } : prev))
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('audit_log', (e) => {
        touch()
        try {
          const log: AuditLog = JSON.parse((e as MessageEvent).data)
          setLogs((prev) => [log, ...prev.filter((x) => x.id !== log.id)].slice(0, 250))
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('chat_message', (e) => {
        touch()
        try {
          const msg: ChatMessage = JSON.parse((e as MessageEvent).data)
          setLatestChatEvent(msg)
          if (msg.direction === 'inbound' && activeTabRef.current !== 'messages') {
            setUnreadMessages((n) => n + 1)
          }
          void refreshConversations()
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('chat_message_update', (e) => {
        touch()
        try {
          const msg: ChatMessage = JSON.parse((e as MessageEvent).data)
          setLatestChatEvent(msg)
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('node_update', (e) => {
        touch()
        try {
          const node: DiscoveredNode = JSON.parse((e as MessageEvent).data)
          setMapState((prev) => {
            if (!prev) return prev
            const exists = prev.nodes.some((n) => n.public_key === node.public_key)
            const nodes = exists
              ? prev.nodes.map((n) => (n.public_key === node.public_key ? node : n))
              : [node, ...prev.nodes]
            return { ...prev, nodes }
          })
        } catch {
          /* noop */
        }
      })

      stream.addEventListener('nodes_synced', () => {
        touch()
        void refreshMap()
      })

      stream.addEventListener('rf_packet', (e) => {
        touch()
        try {
          const payload = JSON.parse((e as MessageEvent).data)
          if (payload.packet) setLatestRfPacket(payload.packet)
          setMapState((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              rf_traffic: payload.stats ?? prev.rf_traffic,
              recent_packets: payload.packet
                ? [payload.packet, ...prev.recent_packets].slice(0, 100)
                : prev.recent_packets,
            }
          })
        } catch {
          /* noop */
        }
      })

      stream.onerror = () => {
        if (es !== stream) return
        dropStream()
      }
    }

    connectStream()

    // Watchdog: if no SSE ping/event for >20s (silent mobile/NAT drop), tear down and reconnect
    const watchdogInterval = window.setInterval(() => {
      if (closed || document.visibilityState === 'hidden') return
      if (Date.now() - lastEventAt > 20000) {
        dropStream()
      }
    }, 5000)

    // Independent 15s status poll so UI truth never depends solely on SSE
    const pollInterval = window.setInterval(() => {
      if (closed || document.visibilityState === 'hidden') return
      void pollStatus()
    }, 15000)

    const handleWake = () => {
      if (closed || document.visibilityState === 'hidden') return
      void pollStatus()
      if (!es || es.readyState !== EventSource.OPEN || Date.now() - lastEventAt > 15000) {
        backoffMs = 1000
        dropStream()
      }
    }

    const handleOffline = () => {
      setBackendOnline(false)
      setSseConnected(false)
    }

    document.addEventListener('visibilitychange', handleWake)
    window.addEventListener('online', handleWake)
    window.addEventListener('offline', handleOffline)

    return () => {
      closed = true
      clearReconnectTimer()
      window.clearInterval(watchdogInterval)
      window.clearInterval(pollInterval)
      document.removeEventListener('visibilitychange', handleWake)
      window.removeEventListener('online', handleWake)
      window.removeEventListener('offline', handleOffline)
      if (es) es.close()
    }
  }, [pollStatus, refreshAll, refreshConversations, refreshMap])

  return (
    <GatewayContext.Provider
      value={{
        activeTab,
        setActiveTab,
        settingsSection,
        setSettingsSection,
        settingsDetailOpen,
        setSettingsDetailOpen,
        chatThreadOpen,
        setChatThreadOpen,
        mobileHeaderAction,
        setMobileHeaderAction,
        accessSubTab,
        setAccessSubTab,
        openSettings,
        loading,
        backendOnline,
        sseConnected,
        me,
        status,
        settings: status?.settings ?? null,
        radio: status?.radio ?? null,
        traffic: status?.traffic ?? null,
        commands,
        roles,
        clients,
        plugins,
        logs,
        conversations,
        mapState,
        unreadMessages,
        clearUnread,
        activeThread,
        setActiveThread,
        openDmThread,
        latestChatEvent,
        latestRfPacket,
        toasts,
        toast,
        dismissToast,
        refreshAll,
        refreshMap,
        refreshConversations,
        refreshLogs,
        openQuickConnect: false,
        setOpenQuickConnect,
        registerPrefill,
        setRegisterPrefill,
      }}
    >
      {children}
    </GatewayContext.Provider>
  )
}

export function useGateway() {
  const ctx = useContext(GatewayContext)
  if (!ctx) throw new Error('useGateway must be used inside GatewayProvider')
  return ctx
}
