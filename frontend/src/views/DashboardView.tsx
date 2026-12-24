import React, { useState } from 'react'
import {
  Activity,
  Battery,
  ChevronRight,
  Clock,
  Gauge,
  MessageSquare,
  Radio,
  Send,
  Signal,
} from 'lucide-react'
import { formatLocalTime, formatTimeAgo } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { AuditLog } from '../types'
import { Card } from '../components/ui'
import { EventDetailModal, EventStatusIcon, eventStatusMeta } from '../components/EventDetailModal'

function parseBattery(mv: number | null | undefined) {
  if (!mv) return { label: '—', tone: 'text-slate-400' }
  const v = mv / 1000
  const pct = Math.max(0, Math.min(100, Math.round(((v - 3.3) / (4.2 - 3.3)) * 100)))
  const tone = pct < 20 ? 'text-rose-400' : pct < 50 ? 'text-amber-400' : 'text-emerald-400'
  return { label: `${pct}% · ${v.toFixed(2)}V`, tone }
}

export function DashboardView() {
  const { radio, traffic, mapState, logs, setActiveTab, openSettings } = useGateway()
  const [selectedEvent, setSelectedEvent] = useState<AuditLog | null>(null)

  const info = radio?.self_info
  const stats = radio?.radio_stats
  const rf = mapState?.rf_traffic
  const bat = parseBattery(info?.battery_mv)
  const rfTone =
    rf?.activity_level === 'high'
      ? 'text-rose-400'
      : rf?.activity_level === 'moderate'
        ? 'text-amber-400'
        : rf?.activity_level === 'quiet'
          ? 'text-emerald-400'
          : 'text-slate-400'

  // Surface only gateway operational events on Home (public channel chat lives in Chat)
  const gatewayEvents = logs.filter((l) => l.status !== 'channel_rx')

  return (
    <div className="mx-auto w-full max-w-4xl space-y-4 p-3.5 sm:p-5">
      {/* Live Companion Radio Status Card (pure status — all radio controls live in Settings -> Radio) */}
      <Card className="p-4">
        <button
          type="button"
          onClick={() => openSettings('radio')}
          className="flex w-full items-center justify-between gap-3 text-left group cursor-pointer"
        >
          <div className="flex min-w-0 items-center gap-3">
            <div
              className={`grid h-11 w-11 shrink-0 place-items-center rounded-2xl border ${
                radio?.connected
                  ? 'border-emerald-500/40 bg-emerald-500/12 text-emerald-400'
                  : 'border-rose-500/35 bg-rose-500/10 text-rose-400'
              }`}
            >
              <Radio className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="truncate text-base font-semibold text-white">
                  {info?.name || 'Companion Offline'}
                </h1>
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${
                    radio?.connected ? 'bg-emerald-400' : 'bg-rose-400'
                  }`}
                />
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 font-mono text-[11px] text-slate-400">
                <span>{radio?.mode?.toUpperCase()}</span>
                {info?.radio_freq && (
                  <span>
                    {info.radio_freq} MHz · SF{info.radio_sf}
                  </span>
                )}
                {!radio?.connected && radio?.last_error && (
                  <span className="truncate text-rose-300">{radio.last_error}</span>
                )}
              </div>
            </div>
          </div>
          <ChevronRight className="h-4 w-4 shrink-0 text-slate-600 transition-colors group-hover:text-slate-300" />
        </button>

        {/* Structured Live Node Telemetry Grid */}
        <div className="mt-4 grid grid-cols-2 divide-x divide-y divide-slate-800/70 overflow-hidden rounded-xl border border-slate-800/80 bg-[#090d14] sm:grid-cols-4 sm:divide-y-0">
          <TelemetryCell
            icon={<Battery className={`h-4 w-4 ${bat.tone}`} />}
            label="Battery"
            value={bat.label}
          />
          <TelemetryCell
            icon={<Signal className="h-4 w-4 text-cyan-400" />}
            label="Noise Floor"
            value={stats?.radio?.noise_floor != null ? `${stats.radio.noise_floor} dBm` : '—'}
          />
          <TelemetryCell
            icon={<Activity className={`h-4 w-4 ${rfTone}`} />}
            label="Live RF"
            value={`${rf?.packets_1m ?? 0}/m${rf?.last_snr != null ? ` · ${rf.last_snr > 0 ? '+' : ''}${rf.last_snr.toFixed(1)}dB` : ''}`}
            onClick={() => setActiveTab('map')}
          />
          <TelemetryCell
            icon={<Clock className="h-4 w-4 text-slate-400" />}
            label="Airtime TX / RX"
            value={
              stats?.radio?.tx_air_secs != null
                ? `${stats.radio.tx_air_secs}s / ${stats.radio.rx_air_secs ?? 0}s`
                : '—'
            }
          />
        </div>
      </Card>

      {/* Always-Visible Live Airtime Budget */}
      {traffic && (
        <Card className="p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <span className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              <Gauge className="h-4 w-4 text-sky-400" />
              <span>Airtime Budget</span>
            </span>
            <button
              type="button"
              onClick={() => openSettings('traffic')}
              className="text-xs font-medium text-slate-400 hover:text-slate-200 cursor-pointer"
            >
              Policy →
            </button>
          </div>
          <div className="grid grid-cols-3 gap-3">
            {(
              [
                ['direct', 'Direct', <Send key="d" className="h-3.5 w-3.5 text-sky-400" />],
                ['messages', 'Chat', <MessageSquare key="m" className="h-3.5 w-3.5 text-cyan-400" />],
                ['flood', 'Flood', <Radio key="f" className="h-3.5 w-3.5 text-amber-400" />],
              ] as const
            ).map(([k, label, icon]) => {
              const l = traffic.lanes[k]
              const pct = l.capacity > 0 ? Math.min(100, (l.available / l.capacity) * 100) : 0
              const bar = l.available_whole <= 0 ? 'bg-rose-500' : pct < 35 ? 'bg-amber-400' : 'bg-emerald-500'
              return (
                <div key={k} className="space-y-1.5 rounded-xl border border-slate-800/80 bg-[#090d14] p-2.5">
                  <div className="flex items-center justify-between gap-1 text-xs">
                    <span className="flex items-center gap-1.5 font-medium text-slate-200">
                      {icon}
                      {label}
                    </span>
                    <span className="font-mono font-semibold text-white">
                      {l.available_whole}/{l.capacity}
                    </span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-slate-800">
                    <div className={`h-full rounded-full transition-all ${bar}`} style={{ width: `${pct}%` }} />
                  </div>
                  <div className="font-mono text-[10px] text-slate-500">1 / {l.refill_seconds}s</div>
                </div>
              )
            })}
          </div>
        </Card>
      )}

      {/* Gateway Events Feed (commands, denials, alerts — excludes public channel chatter) */}
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-2.5">
          <span className="text-xs font-medium text-slate-400">Gateway Events</span>
          <button
            type="button"
            onClick={() => openSettings('logs')}
            className="text-xs font-medium text-sky-400 hover:text-sky-300 cursor-pointer"
          >
            All logs →
          </button>
        </div>
        <div className="divide-y divide-slate-800/60">
          {gatewayEvents.slice(0, 8).map((l) => {
            const st = eventStatusMeta(l.status)
            return (
              <button
                key={l.id}
                type="button"
                onClick={() => setSelectedEvent(l)}
                className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-slate-800/45 active:bg-slate-800/70 cursor-pointer"
              >
                <div className="shrink-0">
                  <EventStatusIcon status={l.status} direction={l.direction} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold text-slate-100">
                      {l.sender_name || 'Unknown'}
                    </span>
                    <span className="shrink-0 font-mono text-[10px] text-slate-500" title={l.timestamp}>
                      {formatTimeAgo(l.timestamp).seconds < 3600
                        ? formatTimeAgo(l.timestamp).label
                        : formatLocalTime(l.timestamp)}
                    </span>
                  </div>
                  <div className="mt-0.5 flex items-center gap-2">
                    <span className="truncate font-mono text-xs text-slate-300">
                      {l.raw_text || l.command_name || '—'}
                    </span>
                    <span className="shrink-0 text-[10px] font-medium text-slate-500">· {st.label}</span>
                  </div>
                  {l.reply_text && (
                    <div className="truncate font-mono text-[11px] text-sky-300/80">↳ {l.reply_text}</div>
                  )}
                </div>
                <ChevronRight className="h-4 w-4 shrink-0 text-slate-600" />
              </button>
            )
          })}
          {gatewayEvents.length === 0 && (
            <div className="px-4 py-8 text-center text-xs text-slate-500">
              No command or alert events yet. Public channel messages are in{' '}
              <button
                type="button"
                onClick={() => setActiveTab('messages')}
                className="font-medium text-sky-400 hover:underline cursor-pointer"
              >
                Chat
              </button>
              .
            </div>
          )}
        </div>
      </Card>

      <EventDetailModal event={selectedEvent} onClose={() => setSelectedEvent(null)} />
    </div>
  )
}

function TelemetryCell({
  icon,
  label,
  value,
  onClick,
}: {
  icon: React.ReactNode
  label: string
  value: string
  onClick?: () => void
}) {
  const Tag = onClick ? 'button' : 'div'
  return (
    <Tag
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      className={`flex flex-col gap-1 px-3 py-2.5 text-left ${onClick ? 'hover:bg-slate-800/40 cursor-pointer' : ''}`}
    >
      <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
        {icon}
        <span>{label}</span>
      </div>
      <div className="truncate font-mono text-sm font-semibold text-white">{value}</div>
    </Tag>
  )
}
