import React from 'react'
import {
  Activity,
  Bluetooth,
  ChevronLeft,
  Home,
  Map as MapIcon,
  MessageSquare,
  Radio,
  Settings,
  Usb,
  Wifi,
  X,
} from 'lucide-react'
import { GatewayProvider, useGateway } from './context/GatewayContext'
import { DashboardView } from './views/DashboardView'
import { MapView } from './views/MapView'
import { MessagesView } from './views/MessagesView'
import { SettingsView } from './views/SettingsView'
import type { SettingsSection, TabId } from './types'

const SETTINGS_LABELS: Record<SettingsSection, string> = {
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

function Shell() {
  const {
    activeTab,
    setActiveTab,
    settingsSection,
    settingsDetailOpen,
    setSettingsDetailOpen,
    chatThreadOpen,
    setChatThreadOpen,
    mobileHeaderAction,
    activeThread,
    conversations,
    backendOnline,
    sseConnected,
    me,
    radio,
    traffic,
    mapState,
    unreadMessages,
    toasts,
    dismissToast,
    refreshAll,
    openSettings,
  } = useGateway()

  const activeThreadTitle =
    activeThread.kind === 'channel'
      ? `#${conversations.channels.find((c) => c.channel_idx === activeThread.channel_idx)?.name || 'Public'}`
      : conversations.dms.find((d) => d.peer_prefix === activeThread.peer_prefix)?.name ||
        activeThread.peer_prefix ||
        'Direct Message'

  const mobileBack =
    activeTab === 'settings' && settingsDetailOpen
      ? { title: SETTINGS_LABELS[settingsSection], onBack: () => setSettingsDetailOpen(false) }
      : activeTab === 'messages' && chatThreadOpen
        ? { title: activeThreadTitle, onBack: () => setChatThreadOpen(false) }
        : null

  const modeIcon =
    radio?.mode === 'tcp' ? (
      <Wifi className="h-3.5 w-3.5" />
    ) : radio?.mode === 'ble' ? (
      <Bluetooth className="h-3.5 w-3.5" />
    ) : (
      <Usb className="h-3.5 w-3.5" />
    )
  const modeLabel = radio?.mode === 'tcp' ? 'TCP' : radio?.mode === 'ble' ? 'BLE' : 'USB'

  const nav: {
    id: TabId
    label: string
    Icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
    badge?: string | number
    highlight?: boolean
  }[] = [
    { id: 'dashboard', label: 'Home', Icon: Home },
    {
      id: 'messages',
      label: 'Chat',
      Icon: MessageSquare,
      badge: unreadMessages > 0 ? `+${unreadMessages}` : undefined,
      highlight: unreadMessages > 0,
    },
    { id: 'map', label: 'Map', Icon: MapIcon },
    { id: 'settings', label: 'Settings', Icon: Settings },
  ]

  const rf = mapState?.rf_traffic

  return (
    <div className="flex h-full w-full flex-col overflow-hidden bg-[#090d14] text-slate-100">
      {/* Unified Top Bar (doubles as native Back + Title bar on mobile drill-downs) */}
      <header className="shrink-0 border-b border-slate-800/80 bg-[#0d131d] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)]">
        <div className="flex h-13 items-center justify-between gap-2 px-3 sm:px-4">
          {mobileBack ? (
            <>
              {/* Mobile Drill-Down Back Button + Title */}
              <div className="flex min-w-0 items-center gap-2 md:hidden">
                <button
                  type="button"
                  onClick={mobileBack.onBack}
                  className="inline-flex h-9 shrink-0 items-center gap-0.5 rounded-xl border border-slate-700/80 bg-slate-800/80 pl-1.5 pr-2.5 text-xs font-semibold text-sky-300 transition-colors active:scale-95 hover:bg-slate-800 cursor-pointer"
                >
                  <ChevronLeft className="h-4 w-4" />
                  <span>Back</span>
                </button>
                <span className="truncate text-sm font-semibold text-white">{mobileBack.title}</span>
              </div>
              {/* Desktop Brand */}
              <div className="hidden min-w-0 items-center gap-2 md:flex">
                <div className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-sky-500 to-cyan-500 text-white shadow-sm shadow-sky-900/50">
                  <Radio className="h-3.5 w-3.5" />
                </div>
                <span className="truncate text-sm font-semibold tracking-tight text-white">MeshCore</span>
              </div>
            </>
          ) : (
            <div className="flex min-w-0 items-center gap-2">
              <div className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-sky-500 to-cyan-500 text-white shadow-sm shadow-sky-900/50">
                <Radio className="h-3.5 w-3.5" />
              </div>
              <span className="truncate text-sm font-semibold tracking-tight text-white">MeshCore</span>
            </div>
          )}

        <div className="flex shrink-0 items-center gap-2">
          {/* On mobile drill-downs, show contextual action (Save / Connect / Menu) right in the top bar */}
          {mobileBack && mobileHeaderAction && (
            <div className="flex items-center gap-1.5 md:hidden">{mobileHeaderAction}</div>
          )}

          {/* Live RF mini-indicator (desktop) */}
          <button
            type="button"
            onClick={() => setActiveTab('map')}
            title="Open Mesh Map & Live RF Traffic"
            className="hidden items-center gap-2 rounded-full border border-slate-800 bg-[#090d14] px-3 py-1 font-mono text-xs text-slate-300 hover:border-slate-700 md:inline-flex cursor-pointer"
          >
            <Activity
              className={`h-3.5 w-3.5 ${
                rf?.activity_level === 'high'
                  ? 'text-rose-400'
                  : rf?.activity_level === 'moderate'
                    ? 'text-amber-400'
                    : rf?.activity_level === 'quiet'
                      ? 'text-emerald-400'
                      : 'text-slate-500'
              }`}
            />
            <span>{rf?.packets_1m ?? 0}/m</span>
            {traffic && (
              <span className="border-l border-slate-800 pl-2 text-slate-400">
                D:{traffic.lanes.direct.available_whole} M:{traffic.lanes.messages.available_whole} F:
                {traffic.lanes.flood.available_whole}
              </span>
            )}
          </button>

          {/* Companion Connection Pill (hidden on mobile drill-downs when contextual action is shown; taps open Settings -> Radio) */}
          <button
            type="button"
            onClick={() => openSettings('radio')}
            className={`${
              mobileBack && mobileHeaderAction ? 'hidden md:inline-flex' : 'inline-flex'
            } max-w-[185px] items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors sm:max-w-xs sm:px-3 cursor-pointer ${
              !backendOnline
                ? 'border-amber-500/45 bg-amber-500/12 text-amber-200 hover:bg-amber-500/20'
                : radio?.connected
                  ? 'border-emerald-500/40 bg-emerald-500/12 text-emerald-200 hover:bg-emerald-500/20'
                  : 'border-rose-500/40 bg-rose-500/10 text-rose-200 hover:bg-rose-500/20'
            }`}
          >
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                !backendOnline
                  ? 'animate-pulse bg-amber-400'
                  : radio?.connected
                    ? 'bg-emerald-400 shadow-[0_0_8px_#34d399]'
                    : 'bg-rose-400'
              }`}
            />
            <span className="shrink-0">{modeIcon}</span>
            <span className="truncate">
              {!backendOnline
                ? 'Server Offline'
                : radio?.connected
                  ? `${modeLabel}: ${radio.self_info?.name || radio.endpoint}`
                  : `${modeLabel} Off`}
            </span>
          </button>

          {/* Proxy / Ingress User Pill */}
          {me && (
            <div
              className="hidden items-center gap-1.5 rounded-full border border-sky-500/30 bg-sky-500/10 px-3 py-1 text-xs text-sky-300 sm:inline-flex"
              title={`SSE: ${sseConnected ? 'Live' : 'Reconnecting'}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${sseConnected ? 'bg-sky-400' : 'bg-amber-400'}`} />
              <span>{me.name || me.user}</span>
            </div>
          )}
        </div>
        </div>
      </header>

      {/* Unmistakable Backend / Live-Stream Disconnection Banner (desktop + mobile) */}
      {(!backendOnline || !sseConnected) && (
        <div
          className={`flex shrink-0 items-center justify-between gap-2 border-b px-3 py-1.5 text-xs sm:px-4 ${
            !backendOnline
              ? 'border-rose-500/35 bg-rose-500/15 text-rose-200'
              : 'border-amber-500/30 bg-amber-500/12 text-amber-200'
          }`}
        >
          <div className="flex items-center gap-2 truncate">
            <span
              className={`h-2 w-2 shrink-0 animate-pulse rounded-full ${
                !backendOnline ? 'bg-rose-400' : 'bg-amber-400'
              }`}
            />
            <span className="truncate">
              {!backendOnline
                ? 'Gateway backend unreachable — reconnecting automatically…'
                : 'Live event stream reconnecting — polling status every 15s…'}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void refreshAll()}
            className="shrink-0 rounded-md border border-current/30 px-2 py-0.5 text-[11px] font-medium hover:bg-white/10 cursor-pointer"
          >
            Retry now
          </button>
        </div>
      )}

      {/* Main Body */}
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        {/* Desktop Sidebar Rail */}
        <aside className="hidden shrink-0 flex-col gap-1 border-r border-slate-800 bg-[#0d131d] p-3 md:flex md:w-52">
          {nav.map((item) => {
            const active = activeTab === item.id
            const Icon = item.Icon
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`flex shrink-0 items-center justify-between gap-2.5 rounded-xl border px-3 py-2.5 text-sm font-medium transition-all cursor-pointer ${
                  active
                    ? 'border-sky-500/40 bg-sky-500/15 text-white shadow-sm'
                    : 'border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-100'
                }`}
              >
                <span className="flex items-center gap-3">
                  <Icon className={`h-[18px] w-[18px] ${active ? 'text-sky-400' : 'text-slate-500'}`} strokeWidth={active ? 2.2 : 1.8} />
                  <span>{item.label}</span>
                </span>
                {item.badge !== undefined && (
                  <span className="rounded-full bg-sky-500 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                    {item.badge}
                  </span>
                )}
              </button>
            )
          })}
        </aside>

        {/* Active Workspace with clean tab-change transition */}
        <main
          className={
            activeTab === 'map' || activeTab === 'messages'
              ? 'flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden'
              : 'min-h-0 min-w-0 flex-1 overflow-y-auto overflow-x-hidden'
          }
        >
          <div
            key={activeTab}
            className={
              activeTab === 'map' || activeTab === 'messages'
                ? 'mc-view-enter flex min-h-0 flex-1 flex-col overflow-hidden'
                : 'mc-view-enter w-full'
            }
          >
            {activeTab === 'dashboard' && <DashboardView />}
            {activeTab === 'messages' && <MessagesView />}
            {activeTab === 'map' && <MapView />}
            {activeTab === 'settings' && <SettingsView />}
          </div>
        </main>
      </div>

      {/* Mobile Bottom Tab Bar (4 native-proportioned tabs: Home, Chat, Map, Settings) */}
      <nav className="grid shrink-0 grid-cols-4 border-t border-slate-800 bg-[#0d131d]/95 backdrop-blur-md pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] md:hidden">
        {nav.map((item) => {
          const active = activeTab === item.id
          const Icon = item.Icon
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setActiveTab(item.id)}
              className={`flex min-h-[56px] w-full flex-col items-center justify-center gap-1 py-2 text-[11px] font-medium transition-all active:scale-95 cursor-pointer ${
                active ? 'text-sky-400' : 'text-slate-400'
              }`}
            >
              <span className="relative inline-flex items-center justify-center">
                <Icon className="h-6 w-6" strokeWidth={active ? 2.2 : 1.75} />
                {item.badge !== undefined && (
                  <span className="absolute -top-1.5 -right-3 rounded-full bg-sky-500 px-1.5 py-0.25 font-mono text-[9px] font-bold leading-tight text-white shadow-sm">
                    {item.badge}
                  </span>
                )}
              </span>
              <span className="leading-none">{item.label}</span>
            </button>
          )
        })}
      </nav>

      {/* Toast Stack */}
      <div className="pointer-events-none fixed right-4 bottom-20 z-[600] flex flex-col gap-2 md:bottom-4">
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`pointer-events-auto flex items-center gap-3 rounded-xl border px-3.5 py-2.5 text-xs font-medium shadow-xl backdrop-blur-md ${
              t.kind === 'err'
                ? 'border-rose-500/50 bg-[#1a1016]/95 text-rose-200'
                : t.kind === 'info'
                  ? 'border-sky-500/50 bg-[#0e1726]/95 text-sky-200'
                  : 'border-emerald-500/45 bg-[#0f1d18]/95 text-emerald-200'
            }`}
          >
            <span>{t.message}</span>
            <button type="button" onClick={() => dismissToast(t.id)} className="opacity-70 hover:opacity-100 cursor-pointer">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function App() {
  return (
    <GatewayProvider>
      <Shell />
    </GatewayProvider>
  )
}
