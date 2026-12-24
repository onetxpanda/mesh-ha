import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Check,
  CheckCheck,
  ChevronDown,
  ChevronUp,
  CornerDownRight,
  Hash,
  MessageSquarePlus,
  MoreHorizontal,
  Plus,
  Radio,
  Reply,
  Search,
  Send,
  Trash2,
  UserPlus,
  X,
} from 'lucide-react'
import { api, formatLocalTime, utf8Bytes } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { ChatMessage } from '../types'
import { Badge, Button, Modal, StatusBadge, inputCls, labelCls } from '../components/ui'

const READ_STORAGE_KEY = 'mc_thread_last_read_v1'
function loadReadMap(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(READ_STORAGE_KEY) || '{}') as Record<string, string>
  } catch {
    return {}
  }
}
function saveReadMap(map: Record<string, string>) {
  try {
    localStorage.setItem(READ_STORAGE_KEY, JSON.stringify(map))
  } catch {
    /* ignore quota */
  }
}

const MENTION_SPLIT_RE = /(@\[[^\]]+\])/g
const LEADING_MENTION_RE = /^@\[([^\]]+)\]\s*/
const STANDALONE_REACTION_RE = /^@\[([^\]]+)\]\s*(\p{Extended_Pictographic}(?:\uFE0F|\u200D\p{Extended_Pictographic})*)$/u

function snippetText(text: string, maxLen = 78) {
  const clean = text.replace(/\s+/g, ' ').trim()
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean
}

function mentionsSelf(text: string, selfName: string): boolean {
  if (!selfName.trim()) return false
  const target = `@[${selfName.trim().toLowerCase()}]`
  return text.toLowerCase().includes(target)
}

function renderTextWithMentions(text: string, selfName: string): React.ReactNode {
  const selfLower = selfName.trim().toLowerCase()
  const parts = text.split(MENTION_SPLIT_RE)
  return parts.map((part, idx) => {
    if (part.startsWith('@[') && part.endsWith(']')) {
      const inner = part.slice(2, -1)
      const isMe = Boolean(selfLower && inner.toLowerCase() === selfLower)
      return (
        <span
          key={idx}
          className={`inline-block rounded-md px-1.5 py-0.25 font-medium ${
            isMe
              ? 'bg-amber-400/20 text-amber-200 ring-1 ring-amber-400/40'
              : 'bg-sky-400/15 text-sky-300 ring-1 ring-sky-400/30'
          }`}
        >
          @{inner}
        </span>
      )
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>
  })
}

export function MessagesView() {
  const {
    conversations,
    activeThread,
    setActiveThread,
    chatThreadOpen: mobileShowThread,
    setChatThreadOpen: setMobileShowThread,
    setMobileHeaderAction,
    latestChatEvent,
    settings,
    radio,
    mapState,
    clients,
    refreshConversations,
    setRegisterPrefill,
    openSettings,
    toast,
  } = useGateway()

  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [newDmOpen, setNewDmOpen] = useState(false)
  const [newDmSearch, setNewDmSearch] = useState('')
  const [newDmKey, setNewDmKey] = useState('')
  const [newChanOpen, setNewChanOpen] = useState(false)
  const [chanIdx, setChanIdx] = useState(1)
  const [chanName, setChanName] = useState('#local')
  const [chanSecret, setChanSecret] = useState('')
  const [replyTarget, setReplyTarget] = useState<ChatMessage | null>(null)
  const [highlightedId, setHighlightedId] = useState<number | null>(null)
  const [threadMenuOpen, setThreadMenuOpen] = useState(false)
  const [confirmClearArmed, setConfirmClearArmed] = useState(false)
  const [expandedRepeats, setExpandedRepeats] = useState<Record<number, boolean>>({})
  const [readMap, setReadMap] = useState<Record<string, string>>(loadReadMap)

  const threadStorageId =
    activeThread.kind === 'channel'
      ? `ch:${activeThread.channel_idx ?? 0}`
      : `dm:${activeThread.peer_prefix || ''}`

  const markThreadRead = useCallback((tid: string, ts?: string | null) => {
    const stamp = ts || new Date().toISOString()
    setReadMap((prev) => {
      if (prev[tid] && prev[tid] >= stamp) return prev
      const next = { ...prev, [tid]: stamp }
      saveReadMap(next)
      return next
    })
  }, [])

  const endRef = useRef<HTMLDivElement | null>(null)
  const composerRef = useRef<HTMLInputElement | null>(null)
  const msgElsRef = useRef<Record<number, HTMLDivElement | null>>({})
  const selfName = radio?.self_info?.name || ''

  const loadMessages = useCallback(async () => {
    const params = new URLSearchParams({ kind: activeThread.kind, limit: '200' })
    if (activeThread.kind === 'channel') {
      params.set('channel_idx', String(activeThread.channel_idx ?? 0))
    } else if (activeThread.peer_key || activeThread.peer_prefix) {
      params.set('peer_key', activeThread.peer_key || activeThread.peer_prefix || '')
    }
    try {
      const res = await api<{ messages: ChatMessage[] }>(`/api/messages?${params}`)
      setMessages(res.messages)
      const latestTs = res.messages.length ? res.messages[res.messages.length - 1].timestamp : new Date().toISOString()
      markThreadRead(threadStorageId, latestTs)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed loading messages', 'err')
    }
  }, [activeThread, markThreadRead, threadStorageId, toast])

  useEffect(() => {
    setReplyTarget(null)
    setThreadMenuOpen(false)
    setConfirmClearArmed(false)
    void loadMessages()
  }, [loadMessages])

  useEffect(() => {
    if (!latestChatEvent) return
    const matches =
      (latestChatEvent.kind === 'channel' &&
        activeThread.kind === 'channel' &&
        latestChatEvent.channel_idx === activeThread.channel_idx) ||
      (latestChatEvent.kind === 'dm' &&
        activeThread.kind === 'dm' &&
        latestChatEvent.peer_prefix === activeThread.peer_prefix)
    if (matches) {
      setMessages((prev) => {
        const idx = prev.findIndex((m) => m.id === latestChatEvent.id)
        if (idx >= 0) {
          const next = [...prev]
          next[idx] = latestChatEvent
          return next
        }
        return [...prev, latestChatEvent]
      })
      markThreadRead(threadStorageId, latestChatEvent.timestamp)
    }
  }, [latestChatEvent, activeThread, markThreadRead, threadStorageId])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length])

  const maxBytes = settings?.max_reply_bytes ?? 140
  const draftBytes = utf8Bytes(draft.trim())
  const estChunks = draftBytes === 0 ? 0 : Math.ceil(draftBytes / Math.max(32, maxBytes - 8))

  async function handleSend(e: React.FormEvent) {
    e.preventDefault()
    if (!draft.trim()) return
    setSending(true)
    try {
      const body =
        activeThread.kind === 'channel'
          ? {
              kind: 'channel',
              channel_idx: activeThread.channel_idx ?? 0,
              text: draft.trim(),
              reply_to_msg_id: replyTarget?.id ?? null,
            }
          : {
              kind: 'dm',
              destination: activeThread.peer_key || activeThread.peer_prefix,
              text: draft.trim(),
              reply_to_msg_id: replyTarget?.id ?? null,
            }
      await api('/api/messages/send', { method: 'POST', body: JSON.stringify(body) })
      setDraft('')
      setReplyTarget(null)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Send failed', 'err')
    } finally {
      setSending(false)
    }
  }

  function startReply(msg: ChatMessage) {
    setReplyTarget(msg)
    if (activeThread.kind === 'channel') {
      const tag = `@[${msg.sender_name}] `
      setDraft((prev) => {
        const stripped = prev.replace(LEADING_MENTION_RE, '')
        return `${tag}${stripped}`
      })
    }
    window.setTimeout(() => composerRef.current?.focus(), 0)
  }

  function jumpToMessage(id: number) {
    const el = msgElsRef.current[id]
    if (!el) return
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    setHighlightedId(id)
    window.setTimeout(() => {
      setHighlightedId((cur) => (cur === id ? null : cur))
    }, 1600)
  }

  // Resolve exact + heuristic @[Sender] reply links and collapse standalone emoji reactions onto parent bubbles
  const { visibleMessages, replyParentMap, reactionsByMsg } = useMemo(() => {
    const byId = new Map<number, ChatMessage>()
    for (const m of messages) byId.set(m.id, m)

    const parentMap = new Map<number, { parent: ChatMessage; exact: boolean }>()
    const reactions = new Map<number, Map<string, string[]>>()
    const collapsedIds = new Set<number>()

    const findLatestFromSender = (idx: number, targetLower: string): ChatMessage | null => {
      const floor = Math.max(0, idx - 60)
      for (let j = idx - 1; j >= floor; j--) {
        const cand = messages[j]
        if (collapsedIds.has(cand.id)) continue
        if (cand.sender_name.trim().toLowerCase() === targetLower) {
          return cand
        }
      }
      return null
    }

    for (let i = 0; i < messages.length; i++) {
      const m = messages[i]
      // Check standalone emoji reaction format: "@[Sender] 👍"
      if (m.kind === 'channel' && !m.reply_to_msg_id) {
        const rxMatch = m.text.trim().match(STANDALONE_REACTION_RE)
        if (rxMatch) {
          const target = findLatestFromSender(i, rxMatch[1].trim().toLowerCase())
          if (target) {
            const emoji = rxMatch[2]
            let byEmoji = reactions.get(target.id)
            if (!byEmoji) {
              byEmoji = new Map()
              reactions.set(target.id, byEmoji)
            }
            const senders = byEmoji.get(emoji) || []
            if (!senders.includes(m.sender_name)) senders.push(m.sender_name)
            byEmoji.set(emoji, senders)
            collapsedIds.add(m.id)
            continue
          }
        }
      }

      if (m.reply_to_msg_id) {
        const exactParent = byId.get(m.reply_to_msg_id)
        if (exactParent) {
          parentMap.set(m.id, { parent: exactParent, exact: true })
          continue
        }
      }

      if (m.kind === 'channel') {
        const mention = m.text.trim().match(LEADING_MENTION_RE)
        if (mention) {
          const target = findLatestFromSender(i, mention[1].trim().toLowerCase())
          if (target) {
            parentMap.set(m.id, { parent: target, exact: false })
          }
        }
      }
    }

    return {
      visibleMessages: messages.filter((m) => !collapsedIds.has(m.id)),
      replyParentMap: parentMap,
      reactionsByMsg: reactions,
    }
  }, [messages])

  async function clearThread() {
    const params = new URLSearchParams({ kind: activeThread.kind })
    if (activeThread.kind === 'channel') params.set('channel_idx', String(activeThread.channel_idx ?? 0))
    else params.set('peer_key', activeThread.peer_key || activeThread.peer_prefix || '')
    await api(`/api/messages?${params}`, { method: 'DELETE' })
    setMessages([])
    await refreshConversations()
    toast('Cleared thread history')
  }

  async function handleCreateChannel(e: React.FormEvent) {
    e.preventDefault()
    try {
      await api(`/api/radio/channels/${chanIdx}`, {
        method: 'PUT',
        body: JSON.stringify({ name: chanName.trim(), secret_hex: chanSecret.trim() || null }),
      })
      toast(`Saved channel ${chanIdx} (${chanName.trim()})`)
      setNewChanOpen(false)
      setChanSecret('')
      await refreshConversations()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed saving channel', 'err')
    }
  }

  const activeChan =
    activeThread.kind === 'channel'
      ? conversations.channels.find((c) => c.channel_idx === activeThread.channel_idx)
      : null
  const activeDm =
    activeThread.kind === 'dm'
      ? conversations.dms.find((d) => d.peer_prefix === activeThread.peer_prefix)
      : null

  // Push a compact ⋯ thread action menu into the unified mobile top bar (eliminating the second header bar)
  useEffect(() => {
    if (!mobileShowThread) {
      setMobileHeaderAction(null)
      return
    }
    setMobileHeaderAction(
      <button
        type="button"
        onClick={() => {
          setConfirmClearArmed(false)
          setThreadMenuOpen((v) => !v)
        }}
        aria-label="Thread Actions"
        className="grid h-9 w-9 place-items-center rounded-xl border border-slate-700/80 bg-slate-800/80 text-slate-200 hover:bg-slate-800 cursor-pointer"
      >
        <MoreHorizontal className="h-4 w-4" />
      </button>
    )
    return () => setMobileHeaderAction(null)
  }, [mobileShowThread, setMobileHeaderAction])

  // Searchable nodes/contacts list for New DM modal
  const dmCandidates = useMemo(() => {
    const q = newDmSearch.trim().toLowerCase()
    const seen = new Set<string>()
    const list: { key: string; prefix: string; name: string; tag: string; priority: number }[] = []
    for (const c of clients) {
      seen.add(c.pubkey_prefix)
      list.push({ key: c.public_key, prefix: c.pubkey_prefix, name: c.name, tag: 'Allowed', priority: 0 })
    }
    for (const n of mapState?.nodes ?? []) {
      if (seen.has(n.pubkey_prefix)) continue
      seen.add(n.pubkey_prefix)
      const prio = n.node_type === 1 ? 1 : n.is_contact ? 2 : 3
      list.push({
        key: n.public_key,
        prefix: n.pubkey_prefix,
        name: n.name || n.pubkey_prefix,
        tag: n.node_type_name === 'chat' ? 'Client' : n.node_type_name,
        priority: prio,
      })
    }
    list.sort((a, b) => a.priority - b.priority || a.name.localeCompare(b.name))
    if (!q) return list.slice(0, 20)
    return list.filter((it) => `${it.name} ${it.key}`.toLowerCase().includes(q)).slice(0, 25)
  }, [clients, mapState?.nodes, newDmSearch])

  return (
    <div className="flex min-h-0 flex-1 overflow-hidden">
      {/* Left Conversations Rail (slides back smoothly on mobile) */}
      <aside
        key={mobileShowThread ? 'rail-hidden' : 'rail-shown'}
        className={`${
          mobileShowThread ? 'hidden md:flex' : 'mc-pop-back flex'
        } w-full shrink-0 flex-col border-r border-slate-800 bg-[#0d131d] md:w-72 md:animate-none`}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-3.5 py-3">
          <span className="text-sm font-semibold text-white">Messages</span>
          <div className="flex items-center gap-1.5">
            <Button size="xs" onClick={() => setNewChanOpen(true)} title="Join / Add Radio Channel">
              <Plus className="h-3.5 w-3.5" /> Ch
            </Button>
            <Button size="xs" onClick={() => setNewDmOpen(true)} title="New Direct Message">
              <MessageSquarePlus className="h-3.5 w-3.5" /> DM
            </Button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-2.5">
          <div className="px-2 pb-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-500">
            Public &amp; Channels
          </div>
          <div className="space-y-1">
            {conversations.channels.map((ch) => {
              const active = activeThread.kind === 'channel' && activeThread.channel_idx === ch.channel_idx
              const tid = `ch:${ch.channel_idx}`
              const hasUnread = Boolean(ch.last_timestamp && (!readMap[tid] || ch.last_timestamp > readMap[tid]) && !active)
              return (
                <button
                  key={ch.channel_idx}
                  type="button"
                  onClick={() => {
                    setActiveThread({ kind: 'channel', channel_idx: ch.channel_idx, peer_key: null, peer_prefix: null })
                    setMobileShowThread(true)
                    markThreadRead(tid, ch.last_timestamp)
                  }}
                  className={`flex w-full flex-col gap-0.5 rounded-xl border px-3 py-2.5 text-left transition-colors cursor-pointer ${
                    active
                      ? 'border-sky-500/40 bg-sky-500/12 text-white'
                      : 'border-transparent text-slate-300 hover:bg-slate-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 truncate text-xs font-semibold">
                      <Hash className="h-3.5 w-3.5 text-sky-400" />
                      {ch.name}
                    </span>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {ch.last_timestamp && (
                        <span className="font-mono text-[10px] text-slate-500">{formatLocalTime(ch.last_timestamp)}</span>
                      )}
                      {hasUnread && <span className="h-2 w-2 rounded-full bg-sky-400" />}
                    </div>
                  </div>
                  <div className="truncate text-[11px] text-slate-500">
                    {ch.last_message ? `${ch.last_sender}: ${ch.last_message}` : 'No messages yet'}
                  </div>
                </button>
              )
            })}
          </div>

          <div className="mt-4 px-2 pb-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-500">
            Direct Messages
          </div>
          <div className="space-y-1">
            {conversations.dms.map((dm) => {
              const active = activeThread.kind === 'dm' && activeThread.peer_prefix === dm.peer_prefix
              const tid = `dm:${dm.peer_prefix}`
              const hasUnread = Boolean(
                dm.last_timestamp &&
                  dm.last_direction === 'inbound' &&
                  (!readMap[tid] || dm.last_timestamp > readMap[tid]) &&
                  !active
              )
              return (
                <button
                  key={dm.peer_prefix}
                  type="button"
                  onClick={() => {
                    setActiveThread({
                      kind: 'dm',
                      channel_idx: null,
                      peer_key: dm.peer_key,
                      peer_prefix: dm.peer_prefix,
                    })
                    setMobileShowThread(true)
                    markThreadRead(tid, dm.last_timestamp)
                  }}
                  className={`flex w-full flex-col gap-0.5 rounded-xl border px-3 py-2.5 text-left transition-colors cursor-pointer ${
                    active
                      ? 'border-sky-500/40 bg-sky-500/12 text-white'
                      : 'border-transparent text-slate-300 hover:bg-slate-800/60'
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <span className="truncate text-xs font-semibold">{dm.name}</span>
                    <div className="flex shrink-0 items-center gap-1.5">
                      {!dm.registered && <Badge tone="warn">new</Badge>}
                      {dm.last_timestamp && (
                        <span className="font-mono text-[10px] text-slate-500">{formatLocalTime(dm.last_timestamp)}</span>
                      )}
                      {hasUnread && <span className="h-2 w-2 rounded-full bg-sky-400" />}
                    </div>
                  </div>
                  <div className="truncate text-[11px] text-slate-500">
                    {dm.last_message
                      ? `${dm.last_direction === 'outbound' ? 'You: ' : ''}${dm.last_message}`
                      : dm.peer_prefix}
                  </div>
                </button>
              )
            })}
            {conversations.dms.length === 0 && (
              <div className="px-2 py-3 text-xs text-slate-500">No DM threads yet.</div>
            )}
          </div>
        </div>
      </aside>

      {/* Main Chat Pane (slides in smoothly when entering a thread on mobile) */}
      <div
        key={`${activeThread.kind}-${activeThread.channel_idx ?? activeThread.peer_prefix ?? '0'}-${mobileShowThread ? 'open' : 'closed'}`}
        className={`${
          mobileShowThread ? 'mc-push-in flex' : 'hidden md:flex'
        } relative min-w-0 flex-1 flex-col bg-[#090d14]`}
      >
        {/* Desktop-only Thread Header (on mobile, Back + Title + ⋯ live in the unified top bar!) */}
        <div className="hidden items-center justify-between gap-2 border-b border-slate-800 bg-[#0d131d] px-5 py-2.5 md:flex">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="truncate text-sm font-semibold text-white">
                {activeThread.kind === 'channel'
                  ? `# ${activeChan?.name || 'Public'}`
                  : `${activeDm?.name || `Node-${activeThread.peer_prefix?.slice(0, 6)}`}`}
              </h2>
              {activeThread.kind === 'channel' ? (
                <Badge tone="neutral">Chat Only</Badge>
              ) : (
                activeDm?.roles.map((r) => (
                  <Badge key={r} tone="sky">{r}</Badge>
                ))
              )}
            </div>
            <p className="truncate text-[11px] text-slate-400">
              {activeThread.kind === 'channel'
                ? `Channel ${activeThread.channel_idx ?? 0} · broadcast`
                : activeDm?.registered
                  ? `${activeThread.peer_prefix}${activeDm.last_snr != null ? ` · ${activeDm.last_snr.toFixed(1)}dB` : ''}`
                  : `${activeThread.peer_prefix} · unregistered`}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {activeThread.kind === 'dm' && !activeDm?.registered && activeThread.peer_key && (
              <Button
                size="xs"
                variant="primary"
                onClick={() => {
                  setRegisterPrefill({
                    name: activeDm?.name || `Node-${activeThread.peer_prefix?.slice(0, 6)}`,
                    public_key: activeThread.peer_key || '',
                  })
                  openSettings('clients')
                }}
              >
                <UserPlus className="h-3.5 w-3.5" /> Allow Client
              </Button>
            )}
            <button
              type="button"
              onClick={() => {
                setConfirmClearArmed(false)
                setThreadMenuOpen((v) => !v)
              }}
              aria-label="Thread Actions"
              className="grid h-8 w-8 place-items-center rounded-lg border border-slate-800 bg-[#090d14] text-slate-300 hover:bg-slate-800 hover:text-white cursor-pointer"
            >
              <MoreHorizontal className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Thread Actions Popover (shared by mobile top bar ⋯ and desktop header ⋯) */}
        {threadMenuOpen && (
          <>
            <div
              className="fixed inset-0 z-30"
              onClick={() => {
                setThreadMenuOpen(false)
                setConfirmClearArmed(false)
              }}
            />
            <div className="mc-pop-in absolute top-2 right-3 z-40 w-48 rounded-2xl border border-slate-700/80 bg-[#0d131d]/95 p-1.5 shadow-2xl backdrop-blur-md md:top-13">
              {activeThread.kind === 'dm' && !activeDm?.registered && activeThread.peer_key && (
                <button
                  type="button"
                  onClick={() => {
                    setThreadMenuOpen(false)
                    setRegisterPrefill({
                      name: activeDm?.name || `Node-${activeThread.peer_prefix?.slice(0, 6)}`,
                      public_key: activeThread.peer_key || '',
                    })
                    openSettings('clients')
                  }}
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium text-sky-300 hover:bg-sky-500/15 cursor-pointer"
                >
                  <UserPlus className="h-3.5 w-3.5" /> Allow Client
                </button>
              )}
              {activeThread.kind === 'channel' && (activeThread.channel_idx ?? 0) > 0 && (
                <button
                  type="button"
                  onClick={async () => {
                    setThreadMenuOpen(false)
                    await api(`/api/radio/channels/${activeThread.channel_idx}`, { method: 'DELETE' })
                    setActiveThread({ kind: 'channel', channel_idx: 0, peer_key: null, peer_prefix: null })
                    await refreshConversations()
                    toast('Removed channel')
                  }}
                  className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium text-amber-300 hover:bg-amber-500/15 cursor-pointer"
                >
                  <Trash2 className="h-3.5 w-3.5" /> Remove Channel
                </button>
              )}
              <button
                type="button"
                onClick={async () => {
                  if (!confirmClearArmed) {
                    setConfirmClearArmed(true)
                    return
                  }
                  setThreadMenuOpen(false)
                  setConfirmClearArmed(false)
                  await clearThread()
                }}
                className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium text-rose-300 hover:bg-rose-500/15 cursor-pointer"
              >
                <Trash2 className="h-3.5 w-3.5" /> {confirmClearArmed ? 'Tap again to clear' : 'Clear History'}
              </button>
            </div>
          </>
        )}

        {/* Message Stream */}
        <div className="flex-1 space-y-3 overflow-y-auto px-3 py-4 sm:px-5">
          {visibleMessages.map((m) => {
            const out = m.direction === 'outbound'
            const isMentioningMe = !out && mentionsSelf(m.text, selfName)
            const replyInfo = replyParentMap.get(m.id)
            const msgReactions = reactionsByMsg.get(m.id)
            const isHighlighted = highlightedId === m.id

            return (
              <div
                key={m.id}
                ref={(el) => {
                  msgElsRef.current[m.id] = el
                }}
                className={`group flex flex-col ${out ? 'items-end' : 'items-start'}`}
              >
                <div
                  className={`max-w-[88%] rounded-2xl border px-3.5 py-2.5 transition-all sm:max-w-[78%] ${
                    isHighlighted ? 'ring-2 ring-amber-400/80 ring-offset-2 ring-offset-[#090d14]' : ''
                  } ${
                    out
                      ? 'border-sky-500/40 bg-sky-500/18 text-slate-100'
                      : isMentioningMe
                        ? 'border-amber-400/45 border-l-4 border-l-amber-400 bg-amber-500/10 text-slate-100'
                        : 'border-slate-800 bg-[#121a27] text-slate-100'
                  }`}
                >
                  {/* Quoted Reply Context Bar */}
                  {replyInfo && (
                    <button
                      type="button"
                      onClick={() => jumpToMessage(replyInfo.parent.id)}
                      className={`mb-2 flex w-full items-center gap-1.5 rounded-lg border-l-2 px-2 py-1 text-left text-[11px] transition-colors cursor-pointer ${
                        out
                          ? 'border-sky-300/70 bg-sky-950/50 text-slate-300 hover:bg-sky-950/80'
                          : 'border-cyan-400/60 bg-slate-900/75 text-slate-400 hover:bg-slate-900'
                      }`}
                      title={replyInfo.exact ? 'Linked reply — click to jump' : 'Matched via @[mention] — click to jump'}
                    >
                      <CornerDownRight className="h-3 w-3 shrink-0 text-slate-500" />
                      <span className="shrink-0 font-semibold text-cyan-300">{replyInfo.parent.sender_name}:</span>
                      <span className="truncate opacity-85">{snippetText(replyInfo.parent.text, 64)}</span>
                    </button>
                  )}

                  <div className="mb-1 flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className={`font-semibold ${out ? 'text-sky-300' : 'text-cyan-300'}`}>{m.sender_name}</span>
                    <span className="font-mono text-slate-500" title={m.timestamp}>
                      {formatLocalTime(m.timestamp)}
                    </span>
                    {m.snr != null && <span className="font-mono text-slate-400">{m.snr > 0 ? '+' : ''}{m.snr.toFixed(1)}dB</span>}
                    {m.path_len != null && (
                      <span className="font-mono text-slate-500">
                        {m.path_len === 0 || m.path_len === 255 ? 'direct' : `${m.path_len}h`}
                      </span>
                    )}
                    {m.is_command && m.command_status && <StatusBadge status={m.command_status} />}
                    <button
                      type="button"
                      onClick={() => startReply(m)}
                      className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10px] font-medium text-slate-400 opacity-75 transition-opacity hover:bg-slate-800/80 hover:text-sky-300 md:opacity-0 md:group-hover:opacity-100 cursor-pointer"
                      title={activeThread.kind === 'channel' ? `Reply with @[${m.sender_name}]` : 'Reply to this message'}
                    >
                      <Reply className="h-3 w-3" />
                    </button>
                  </div>

                  <div className="whitespace-pre-wrap break-words text-sm leading-relaxed">
                    {renderTextWithMentions(m.text, selfName)}
                  </div>

                  {/* Outbound Delivery & Flood Repeat Echoes (like MeshCore One) */}
                  {out && (() => {
                    const repeatCount = m.repeat_count ?? m.repeats?.length ?? 0
                    const repeats = m.repeats ?? []
                    const isExpanded = Boolean(expandedRepeats[m.id])
                    return (
                      <div className="mt-1.5">
                        <div className="flex flex-wrap items-center justify-end gap-2 text-[10px]">
                          {m.kind === 'dm' && (
                            <span
                              className={`inline-flex items-center gap-1 font-medium ${
                                m.acked ? 'text-emerald-300' : 'text-slate-400'
                              }`}
                            >
                              {m.acked ? <CheckCheck className="h-3 w-3" /> : <Check className="h-3 w-3" />}
                              {m.acked ? 'Delivered' : 'Sent'}
                            </span>
                          )}
                          {repeatCount > 0 ? (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedRepeats((prev) => ({ ...prev, [m.id]: !prev[m.id] }))
                              }
                              className="inline-flex items-center gap-1 rounded-full border border-emerald-400/30 bg-emerald-500/12 px-2 py-0.5 font-medium text-emerald-300 transition-colors hover:bg-emerald-500/20 cursor-pointer"
                              title="Show heard flood repeats"
                            >
                              <Radio className="h-2.5 w-2.5" />
                              <span>
                                Heard {repeatCount} {repeatCount === 1 ? 'repeat' : 'repeats'}
                              </span>
                              {repeats.length > 0 &&
                                (isExpanded ? (
                                  <ChevronUp className="h-2.5 w-2.5" />
                                ) : (
                                  <ChevronDown className="h-2.5 w-2.5" />
                                ))}
                            </button>
                          ) : (
                            m.kind === 'channel' && (
                              <span className="inline-flex items-center gap-1 text-slate-400/80">
                                <Check className="h-3 w-3" />
                                Sent
                              </span>
                            )
                          )}
                        </div>
                        {isExpanded && repeats.length > 0 && (
                          <div className="mt-1.5 space-y-1 rounded-xl border border-sky-400/20 bg-[#090d14]/65 px-2.5 py-2 text-[10px] text-slate-300">
                            {repeats.map((rep, rIdx) => {
                              const hopLabels =
                                rep.hop_names && rep.hop_names.length > 0
                                  ? rep.hop_names
                                  : rep.hops.map((h) => h.toUpperCase())
                              return (
                                <div
                                  key={`${rep.timestamp}-${rIdx}`}
                                  className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 border-b border-slate-800/70 pb-1 last:border-b-0 last:pb-0"
                                >
                                  <div className="flex min-w-0 items-center gap-1.5">
                                    <span className="font-mono text-emerald-400/90">#{rIdx + 1}</span>
                                    <span className="font-mono text-slate-400">{rep.path_len}h</span>
                                    <span className="truncate text-slate-200">
                                      {hopLabels.length > 0 ? hopLabels.join(' → ') : 'flood echo'}
                                    </span>
                                  </div>
                                  <div className="flex shrink-0 items-center gap-1.5 font-mono text-slate-400">
                                    {rep.snr != null && (
                                      <span>
                                        {rep.snr > 0 ? '+' : ''}
                                        {rep.snr.toFixed(1)}dB
                                      </span>
                                    )}
                                    {rep.rssi != null && <span>{rep.rssi}dBm</span>}
                                    <span className="text-slate-500">{formatLocalTime(rep.timestamp)}</span>
                                  </div>
                                </div>
                              )
                            })}
                          </div>
                        )}
                      </div>
                    )
                  })()}

                  {/* Collapsed Emoji Reaction Chips */}
                  {msgReactions && msgReactions.size > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {Array.from(msgReactions.entries()).map(([emoji, senders]) => (
                        <span
                          key={emoji}
                          title={senders.join(', ')}
                          className="inline-flex items-center gap-1 rounded-full border border-slate-700/80 bg-[#090d14]/80 px-2 py-0.5 text-xs text-slate-200"
                        >
                          <span>{emoji}</span>
                          <span className="font-mono text-[10px] text-slate-400">{senders.length}</span>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )
          })}
          {visibleMessages.length === 0 && (
            <div className="flex h-full items-center justify-center text-sm text-slate-500">
              No messages in this conversation yet.
            </div>
          )}
          <div ref={endRef} />
        </div>

        {/* Composer with Reply Preview + Live LoRa Byte Counter */}
        <form onSubmit={handleSend} className="border-t border-slate-800 bg-[#0d131d] px-3 py-2.5 sm:px-4 sm:py-3">
          {replyTarget && (
            <div className="mb-2 flex items-center justify-between gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-2.5 py-1.5 text-xs">
              <div className="flex min-w-0 items-center gap-1.5">
                <Reply className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                <span className="shrink-0 font-semibold text-sky-300">Replying to {replyTarget.sender_name}:</span>
                <span className="truncate text-slate-300">{snippetText(replyTarget.text, 64)}</span>
              </div>
              <button
                type="button"
                onClick={() => {
                  setReplyTarget(null)
                  if (activeThread.kind === 'channel') {
                    setDraft((prev) => prev.replace(LEADING_MENTION_RE, ''))
                  }
                }}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
                aria-label="Cancel reply"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
          <div className="flex items-center gap-2">
            <input
              ref={composerRef}
              className={inputCls}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder={
                radio?.connected
                  ? activeThread.kind === 'channel'
                    ? `Broadcast to #${activeChan?.name || 'Public'}...`
                    : `Send DM to ${activeDm?.name || activeThread.peer_prefix}...`
                  : 'Connect companion radio first to transmit...'
              }
            />
            {draftBytes > 0 && (
              <div
                className={`shrink-0 font-mono text-[11px] ${
                  estChunks > 1 ? 'text-amber-300' : 'text-slate-400'
                }`}
              >
                {draftBytes}/{maxBytes}B{estChunks > 1 ? ` · ${estChunks}p` : ''}
              </div>
            )}
            <Button type="submit" variant="primary" size="md" disabled={sending || !draft.trim() || !radio?.connected}>
              <Send className="h-4 w-4" />
            </Button>
          </div>
        </form>
      </div>

      {/* New DM Modal (searchable node/contact picker + manual hex key fallback) */}
      <Modal
        open={newDmOpen}
        onClose={() => {
          setNewDmOpen(false)
          setNewDmSearch('')
          setNewDmKey('')
        }}
        title="New Direct Message"
      >
        <div className="space-y-4">
          <div className="relative">
            <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-500" />
            <input
              className={`${inputCls} pl-9`}
              value={newDmSearch}
              onChange={(e) => setNewDmSearch(e.target.value)}
              placeholder="Search contacts or discovered nodes…"
            />
          </div>

          {dmCandidates.length > 0 && (
            <div className="max-h-56 divide-y divide-slate-800/70 overflow-y-auto rounded-2xl border border-slate-800 bg-[#0b1018]">
              {dmCandidates.map((c) => (
                <button
                  key={c.prefix}
                  type="button"
                  onClick={() => {
                    setActiveThread({ kind: 'dm', channel_idx: null, peer_key: c.key, peer_prefix: c.prefix })
                    setMobileShowThread(true)
                    setNewDmOpen(false)
                    setNewDmSearch('')
                    setNewDmKey('')
                  }}
                  className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs hover:bg-slate-800/50 cursor-pointer"
                >
                  <div className="min-w-0">
                    <div className="truncate font-semibold text-slate-100">{c.name}</div>
                    <div className="font-mono text-[10px] text-slate-500">{c.prefix}</div>
                  </div>
                  <Badge tone={c.tag === 'Allowed' ? 'ok' : c.tag === 'Client' ? 'sky' : 'neutral'}>{c.tag}</Badge>
                </button>
              ))}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault()
              const clean = newDmKey.trim().toLowerCase().replace(/[:\s]/g, '')
              if (!/^[0-9a-f]+$/.test(clean) || (clean.length !== 12 && clean.length !== 64)) {
                toast('Public key must be 12 or 64 hex characters', 'err')
                return
              }
              setActiveThread({ kind: 'dm', channel_idx: null, peer_key: clean, peer_prefix: clean.slice(0, 12) })
              setMobileShowThread(true)
              setNewDmOpen(false)
              setNewDmSearch('')
              setNewDmKey('')
            }}
            className="space-y-2.5 border-t border-slate-800 pt-3"
          >
            <label className={labelCls}>Or enter public key directly</label>
            <div className="flex items-center gap-2">
              <input
                className={`${inputCls} font-mono`}
                value={newDmKey}
                onChange={(e) => setNewDmKey(e.target.value)}
                placeholder="12 or 64 hex chars…"
              />
              <Button type="submit" variant="primary" size="md" className="shrink-0">
                Open
              </Button>
            </div>
          </form>
        </div>
      </Modal>

      {/* Join / Create Channel Modal */}
      <Modal
        open={newChanOpen}
        onClose={() => setNewChanOpen(false)}
        title="Configure Radio Channel"
        subtitle="Creates or joins a channel slot (1–7) on the companion radio"
      >
        <form onSubmit={handleCreateChannel} className="space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className={labelCls}>Slot (1–7)</label>
              <input
                type="number"
                min={1}
                max={7}
                className={`${inputCls} font-mono`}
                value={chanIdx}
                onChange={(e) => setChanIdx(Number(e.target.value))}
                required
              />
            </div>
            <div className="col-span-2">
              <label className={labelCls}>Channel Name</label>
              <input
                className={inputCls}
                value={chanName}
                onChange={(e) => setChanName(e.target.value)}
                placeholder="#local"
                required
              />
            </div>
          </div>
          <div>
            <label className={labelCls}>Custom 16-byte Hex PSK (leave blank for #hashtag auto-key)</label>
            <input
              className={`${inputCls} font-mono`}
              value={chanSecret}
              onChange={(e) => setChanSecret(e.target.value)}
              placeholder="32 hex characters (optional)"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setNewChanOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Save Channel</Button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
