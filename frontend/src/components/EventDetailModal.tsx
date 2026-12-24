import React from 'react'
import {
  ArrowDownLeft,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Copy,
  Hash,
  MessageSquare,
  Radio,
  ShieldAlert,
  Signal,
  Terminal,
  UserPlus,
  XCircle,
} from 'lucide-react'
import { copyToClipboard, formatTimeAgo } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { AuditLog } from '../types'
import { Badge, Button, Modal } from './ui'

export function eventStatusMeta(status: string): {
  label: string
  tone: 'ok' | 'sky' | 'warn' | 'err' | 'neutral'
} {
  switch (status) {
    case 'ok':
      return { label: 'OK', tone: 'ok' }
    case 'sent':
      return { label: 'Sent', tone: 'sky' }
    case 'channel_rx':
      return { label: 'Channel', tone: 'sky' }
    case 'dm_rx':
      return { label: 'DM Received', tone: 'sky' }
    case 'denied_unknown':
      return { label: 'Denied · Unknown', tone: 'err' }
    case 'denied_role':
      return { label: 'Denied · Role', tone: 'err' }
    case 'denied_disabled':
      return { label: 'Denied · Disabled', tone: 'err' }
    case 'unknown_command':
      return { label: 'Unknown Cmd', tone: 'warn' }
    case 'cooldown':
      return { label: 'Cooldown', tone: 'warn' }
    case 'traffic_policy':
      return { label: 'Rate-Limited', tone: 'warn' }
    case 'confirm_pending':
      return { label: 'Pending Confirm', tone: 'warn' }
    case 'error':
      return { label: 'Error', tone: 'err' }
    default:
      return { label: status.replace(/_/g, ' '), tone: 'neutral' }
  }
}

export function EventStatusIcon({ status, direction }: { status: string; direction: string }) {
  if (status === 'ok') return <CheckCircle2 className="h-4 w-4 text-emerald-400" />
  if (status === 'sent') return <ArrowUpRight className="h-4 w-4 text-sky-400" />
  if (status === 'channel_rx') return <MessageSquare className="h-4 w-4 text-cyan-400" />
  if (status.startsWith('denied')) return <ShieldAlert className="h-4 w-4 text-rose-400" />
  if (status === 'error' || status === 'traffic_policy' || status === 'cooldown')
    return <XCircle className="h-4 w-4 text-amber-400" />
  return direction === 'outbound' ? (
    <ArrowUpRight className="h-4 w-4 text-slate-400" />
  ) : (
    <ArrowDownLeft className="h-4 w-4 text-slate-400" />
  )
}

function isHexPubkey(val: string | null | undefined): val is string {
  return Boolean(val && /^[0-9a-fA-F]{12,64}$/.test(val.trim()))
}

function formatFullLocalTime(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    second: '2-digit',
  })
}

function formatMetaValue(val: unknown): string {
  if (val === null || val === undefined) return '—'
  if (typeof val === 'boolean') return val ? 'Yes' : 'No'
  if (typeof val === 'number' || typeof val === 'string') return String(val)
  try {
    return JSON.stringify(val)
  } catch {
    return String(val)
  }
}

export function EventDetailModal({
  event,
  onClose,
}: {
  event: AuditLog | null
  onClose: () => void
}) {
  const { openDmThread, setRegisterPrefill, openSettings, setActiveTab, setActiveThread, clients, toast } =
    useGateway()

  if (!event) return null

  const st = eventStatusMeta(event.status)
  const hasPubkey = isHexPubkey(event.sender_key)
  const isKnownClient =
    event.client_id != null ||
    (hasPubkey &&
      clients.some((c) => c.public_key.toLowerCase().startsWith(event.sender_key!.toLowerCase().slice(0, 12))))

  const metaEntries = event.meta
    ? Object.entries(event.meta).filter(([, v]) => v !== null && v !== undefined && v !== '')
    : []

  const channelIdx =
    event.meta && typeof event.meta.channel_idx === 'number' ? event.meta.channel_idx : null

  const title = event.command_name
    ? `Command: ${event.command_name}`
    : event.sender_name || 'Gateway Event'

  async function copyText(val: string, label: string) {
    const ok = await copyToClipboard(val)
    toast(ok ? `Copied ${label}` : 'Copy failed', ok ? 'ok' : 'err')
  }

  return (
    <Modal
      open={Boolean(event)}
      onClose={onClose}
      title={title}
      subtitle={`${formatFullLocalTime(event.timestamp)} · ${formatTimeAgo(event.timestamp).label}`}
    >
      <div className="space-y-4">
        {/* Structured Summary Strip */}
        <div className="grid grid-cols-2 divide-x divide-y divide-slate-800/70 overflow-hidden rounded-xl border border-slate-800/80 bg-[#090d14]">
          <div className="px-3 py-2.5">
            <div className="text-[11px] font-medium text-slate-400">Status</div>
            <div className="mt-1">
              <Badge tone={st.tone}>{st.label}</Badge>
            </div>
          </div>
          <div className="px-3 py-2.5">
            <div className="text-[11px] font-medium text-slate-400">Direction</div>
            <div className="mt-1 flex items-center gap-1.5 text-xs font-semibold capitalize text-white">
              {event.direction === 'outbound' ? (
                <ArrowUpRight className="h-3.5 w-3.5 text-sky-400" />
              ) : (
                <ArrowDownLeft className="h-3.5 w-3.5 text-emerald-400" />
              )}
              <span>{event.direction}</span>
            </div>
          </div>
          <div className="px-3 py-2.5">
            <div className="flex items-center gap-1 text-[11px] font-medium text-slate-400">
              <Signal className="h-3 w-3 text-cyan-400" /> Signal / Hops
            </div>
            <div className="mt-0.5 font-mono text-xs font-semibold text-white">
              {event.snr != null ? `${event.snr > 0 ? '+' : ''}${event.snr.toFixed(1)} dB` : '—'}
              {event.path_len != null ? ` · ${event.path_len} hop${event.path_len === 1 ? '' : 's'}` : ''}
            </div>
          </div>
          <div className="px-3 py-2.5">
            <div className="flex items-center gap-1 text-[11px] font-medium text-slate-400">
              <Clock className="h-3 w-3 text-slate-400" /> Duration / ID
            </div>
            <div className="mt-0.5 font-mono text-xs font-semibold text-white">
              {event.duration_ms != null ? `${event.duration_ms} ms` : '—'}
              <span className="ml-1.5 text-slate-500">#{event.id}</span>
            </div>
          </div>
        </div>

        {/* Sender / Source */}
        <div className="overflow-hidden rounded-xl border border-slate-800/80 bg-[#090d14] divide-y divide-slate-800/70">
          <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs">
            <span className="text-slate-400">Source</span>
            <span className="truncate font-medium text-white">{event.sender_name || 'Unknown'}</span>
          </div>
          {event.sender_key && (
            <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs">
              <span className="text-slate-400">{hasPubkey ? 'Public Key' : 'Target'}</span>
              <button
                type="button"
                onClick={() => void copyText(event.sender_key!, 'key')}
                className="inline-flex max-w-[240px] items-center gap-1.5 truncate font-mono text-slate-200 hover:text-sky-300 cursor-pointer"
                title="Copy"
              >
                <span className="truncate">{event.sender_key}</span>
                <Copy className="h-3 w-3 shrink-0 text-slate-500" />
              </button>
            </div>
          )}
          {event.command_name && (
            <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs">
              <span className="flex items-center gap-1.5 text-slate-400">
                <Terminal className="h-3.5 w-3.5" /> Command
              </span>
              <span className="font-mono font-semibold text-sky-300">{event.command_name}</span>
            </div>
          )}
          {event.args && (
            <div className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs">
              <span className="text-slate-400">Arguments</span>
              <span className="break-all font-mono text-slate-200">{event.args}</span>
            </div>
          )}
        </div>

        {/* Full Message / Payload */}
        {event.raw_text && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between px-1">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Payload / Message
              </span>
              <button
                type="button"
                onClick={() => void copyText(event.raw_text!, 'message')}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-400 hover:text-slate-200 cursor-pointer"
              >
                <Copy className="h-3 w-3" /> Copy
              </button>
            </div>
            <div className="rounded-xl border border-slate-800/80 bg-[#090d14] p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-slate-100 select-text">
              {event.raw_text}
            </div>
          </div>
        )}

        {/* Full Reply */}
        {event.reply_text && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between px-1">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Gateway Reply
              </span>
              <button
                type="button"
                onClick={() => void copyText(event.reply_text!, 'reply')}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-400 hover:text-slate-200 cursor-pointer"
              >
                <Copy className="h-3 w-3" /> Copy
              </button>
            </div>
            <div className="rounded-xl border border-sky-500/25 bg-sky-500/8 p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-sky-100 select-text">
              {event.reply_text}
            </div>
          </div>
        )}

        {/* Structured Metadata Rows */}
        {metaEntries.length > 0 && (
          <div className="space-y-1.5">
            <div className="px-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Event Details
            </div>
            <div className="overflow-hidden rounded-xl border border-slate-800/80 bg-[#090d14] divide-y divide-slate-800/70">
              {metaEntries.map(([k, v]) => (
                <div key={k} className="flex items-center justify-between gap-3 px-3.5 py-2 text-xs">
                  <span className="capitalize text-slate-400">{k.replace(/_/g, ' ')}</span>
                  <span className="max-w-[240px] truncate font-mono text-slate-200" title={formatMetaValue(v)}>
                    {formatMetaValue(v)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Contextual Actions */}
        {(hasPubkey || channelIdx !== null) && (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-800 pt-3">
            {channelIdx !== null && (
              <Button
                size="sm"
                onClick={() => {
                  setActiveThread({
                    kind: 'channel',
                    channel_idx: channelIdx,
                    peer_key: null,
                    peer_prefix: null,
                  })
                  setActiveTab('messages')
                  onClose()
                }}
              >
                <Hash className="h-3.5 w-3.5" /> Open Channel
              </Button>
            )}
            {hasPubkey && !isKnownClient && (
              <Button
                size="sm"
                onClick={() => {
                  setRegisterPrefill({
                    name: event.sender_name || event.sender_key!.slice(0, 8),
                    public_key: event.sender_key!,
                    notes: `Added from gateway event #${event.id}`,
                  })
                  openSettings('clients')
                  onClose()
                }}
              >
                <UserPlus className="h-3.5 w-3.5" /> Allow Client
              </Button>
            )}
            {hasPubkey && (
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  openDmThread(event.sender_key!)
                  onClose()
                }}
              >
                <Radio className="h-3.5 w-3.5" /> Open DM
              </Button>
            )}
          </div>
        )}
      </div>
    </Modal>
  )
}
