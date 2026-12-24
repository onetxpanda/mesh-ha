import React, { useState } from 'react'
import { ChevronRight, RefreshCw, Search, Signal, Trash2 } from 'lucide-react'
import { api, formatTimeAgo } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { AuditLog } from '../types'
import { Card, ConfirmButton, inputCls } from '../components/ui'
import { EventDetailModal, EventStatusIcon, eventStatusMeta } from '../components/EventDetailModal'

const QUICK_FILTERS: { id: string; label: string }[] = [
  { id: '', label: 'All' },
  { id: 'ok', label: 'OK' },
  { id: 'sent', label: 'Sent' },
  { id: 'channel_rx', label: 'Chat' },
  { id: 'denied_role', label: 'Denied' },
  { id: 'error', label: 'Errors' },
]

export function LogsView({ embedded = false }: { embedded?: boolean }) {
  const { logs, refreshLogs, toast } = useGateway()
  const [statusFilter, setStatusFilter] = useState('')
  const [search, setSearch] = useState('')
  const [busy, setBusy] = useState(false)
  const [selectedEvent, setSelectedEvent] = useState<AuditLog | null>(null)

  async function applyFilter(nextStatus = statusFilter, nextSearch = search) {
    setBusy(true)
    try {
      await refreshLogs(nextStatus, nextSearch)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed refreshing logs', 'err')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={embedded ? 'space-y-3' : 'mx-auto w-full max-w-4xl space-y-3 p-3.5 sm:p-5'}>
      {/* Compact Single Search + Icon Actions Row */}
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-500" />
          <input
            className={`${inputCls} pl-9`}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void applyFilter(statusFilter, search)
            }}
            placeholder="Search activity…"
          />
        </div>
        <button
          type="button"
          title="Refresh"
          onClick={() => void applyFilter(statusFilter, search)}
          className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-slate-800 bg-[#0d131d] text-slate-300 hover:bg-slate-800 hover:text-white cursor-pointer"
        >
          <RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} />
        </button>
        <ConfirmButton
          size="md"
          label={<Trash2 className="h-4 w-4" />}
          confirmLabel="Clear?"
          onConfirm={async () => {
            await api('/api/logs', { method: 'DELETE' })
            await refreshLogs()
            toast('Cleared logs')
          }}
        />
      </div>

      {/* Single Scrollable Row of Compact Filter Pills */}
      <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
        {QUICK_FILTERS.map((f) => (
          <button
            key={f.id || 'all'}
            type="button"
            onClick={() => {
              setStatusFilter(f.id)
              void applyFilter(f.id, search)
            }}
            className={`shrink-0 rounded-full px-3 py-1 text-xs font-medium transition-colors cursor-pointer ${
              statusFilter === f.id
                ? 'bg-sky-500/20 text-sky-200 ring-1 ring-sky-500/50'
                : 'bg-[#0d131d] text-slate-400 ring-1 ring-slate-800 hover:text-slate-200'
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Clean Icon-First Timeline */}
      <Card className="overflow-hidden">
        <div className="divide-y divide-slate-800/60">
          {logs.map((l) => {
            const st = eventStatusMeta(l.status)
            return (
              <button
                key={l.id}
                type="button"
                onClick={() => setSelectedEvent(l)}
                className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left transition-colors hover:bg-slate-800/45 active:bg-slate-800/70 sm:px-4 cursor-pointer"
              >
                <div className="shrink-0" title={st.label}>
                  <EventStatusIcon status={l.status} direction={l.direction} />
                </div>
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-xs font-semibold text-slate-100">
                      {l.sender_name || 'Unknown'}
                    </span>
                    <div className="flex shrink-0 items-center gap-2 font-mono text-[10px] text-slate-500">
                      {l.snr != null && (
                        <span className="inline-flex items-center gap-0.5 text-slate-400">
                          <Signal className="h-3 w-3" />
                          {l.snr.toFixed(1)}
                        </span>
                      )}
                      <span>{formatTimeAgo(l.timestamp).label}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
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
          {logs.length === 0 && (
            <div className="px-4 py-12 text-center text-xs text-slate-500">No matching activity.</div>
          )}
        </div>
      </Card>

      <EventDetailModal event={selectedEvent} onClose={() => setSelectedEvent(null)} />
    </div>
  )
}
