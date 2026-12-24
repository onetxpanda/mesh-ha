import React, { useEffect, useState } from 'react'
import {
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Cpu,
  Download,
  Edit3,
  FileCode,
  Home,
  Play,
  Plus,
  QrCode,
  RefreshCw,
  Save,
  Search,
  Shield,
  Terminal,
  Trash2,
  Users,
  X,
} from 'lucide-react'
import { api, formatKeyShort } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { AccessSubTab, ActionType, Client, CommandItem, HaEntity, RadioContact, Role } from '../types'
import { Badge, Button, Card, ConfirmButton, Modal, Switch, inputCls, labelCls, numInputCls, selectRowCls, textareaCls } from '../components/ui'

function actionTypeMeta(t: ActionType) {
  switch (t) {
    case 'homeassistant':
      return { label: 'Home Assistant', icon: <Home className="h-4 w-4 text-white" />, bg: 'bg-cyan-500/80' }
    case 'shell':
      return { label: 'Shell Script', icon: <Terminal className="h-4 w-4 text-white" />, bg: 'bg-amber-500/80' }
    case 'plugin':
      return { label: 'Python Plugin', icon: <Code2 className="h-4 w-4 text-white" />, bg: 'bg-indigo-500/80' }
    case 'template':
      return { label: 'Template', icon: <FileCode className="h-4 w-4 text-white" />, bg: 'bg-sky-500/80' }
    default:
      return { label: 'Built-in', icon: <Cpu className="h-4 w-4 text-white" />, bg: 'bg-slate-600' }
  }
}

function summarizeCommand(c: CommandItem): string {
  const cfg = c.config || {}
  if (c.action_type === 'shell') return String(cfg.command || '')
  if (c.action_type === 'builtin') return `builtin:${cfg.handler || ''}`
  if (c.action_type === 'plugin') return String(cfg.plugin || '')
  if (c.action_type === 'template') return String(cfg.text || '').slice(0, 60)
  if (c.action_type === 'homeassistant') {
    if (cfg.operation === 'command_ack') return `HA ${cfg.action || 'toggle'}: ${cfg.entity_id || ''}`
    const ents = Array.isArray(cfg.entities) ? cfg.entities : []
    return `HA get: ${ents.map((e: { entity_id?: string }) => e.entity_id).filter(Boolean).join(', ')}`
  }
  return ''
}

export function AccessView({
  embedded = false,
  lockedTab,
}: {
  embedded?: boolean
  lockedTab?: AccessSubTab
}) {
  const {
    commands,
    roles,
    clients,
    plugins,
    status,
    settings,
    accessSubTab,
    setAccessSubTab: setSubTab,
    setMobileHeaderAction,
    refreshAll,
    registerPrefill,
    setRegisterPrefill,
    toast,
  } = useGateway()
  const subTab = lockedTab ?? accessSubTab
  const [expandedRoleId, setExpandedRoleId] = useState<number | null>(null)

  // Modals
  const [cmdModal, setCmdModal] = useState<{ open: boolean; editing: CommandItem | null }>({ open: false, editing: null })
  const [testModal, setTestModal] = useState<CommandItem | null>(null)
  const [roleModal, setRoleModal] = useState<{ open: boolean; editing: Role | null }>({ open: false, editing: null })
  const [clientModal, setClientModal] = useState<{
    open: boolean
    editing: Client | null
    prefill?: { name: string; public_key: string; notes?: string } | null
  }>({ open: false, editing: null })
  const [importContactsOpen, setImportContactsOpen] = useState(false)
  const [importUriOpen, setImportUriOpen] = useState(false)
  const [uriInput, setUriInput] = useState('')
  const [radioContacts, setRadioContacts] = useState<RadioContact[]>([])

  // Plugins editor
  const [activeFile, setActiveFile] = useState<string>('')
  const [fileCode, setFileCode] = useState('')
  const [newPluginOpen, setNewPluginOpen] = useState(false)
  const [newPluginName, setNewPluginName] = useState('')

  // If navigated here from Map or Messages to register a node, jump straight into Clients + Add Client modal
  useEffect(() => {
    if (registerPrefill) {
      setSubTab('clients')
      setClientModal({ open: true, editing: null, prefill: registerPrefill })
      setRegisterPrefill(null)
    }
  }, [registerPrefill, setRegisterPrefill])

  // Load first plugin file when viewing Plugins subtab
  useEffect(() => {
    if (subTab !== 'plugins') return
    if (!activeFile && plugins.files.length > 0) {
      void loadPluginFile(plugins.files[0].name)
    }
  }, [subTab, plugins.files, activeFile])

  async function loadPluginFile(fname: string) {
    setActiveFile(fname)
    try {
      const res = await api<{ content: string }>(`/api/plugins/files/${encodeURIComponent(fname)}`)
      setFileCode(res.content)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed reading plugin file', 'err')
    }
  }

  async function toggleRoleCommand(role: Role, cmdId: number) {
    const has = role.command_ids.includes(cmdId)
    const nextIds = has ? role.command_ids.filter((id) => id !== cmdId) : [...role.command_ids, cmdId]
    try {
      await api(`/api/roles/${role.id}`, {
        method: 'PUT',
        body: JSON.stringify({ command_ids: nextIds }),
      })
      await refreshAll()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Update failed', 'err')
    }
  }

  async function openRadioContacts() {
    setImportContactsOpen(true)
    try {
      const res = await api<{ contacts: RadioContact[] }>('/api/radio/contacts?refresh=true')
      setRadioContacts(res.contacts)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed fetching contacts', 'err')
    }
  }

  const prefix = settings?.command_prefix ?? '!'

  // Push contextual + New / Add button straight into the unified mobile top bar when inside Settings
  useEffect(() => {
    if (!embedded || !lockedTab) return
    if (lockedTab === 'commands') {
      setMobileHeaderAction(
        <Button variant="primary" size="sm" onClick={() => setCmdModal({ open: true, editing: null })}>
          <Plus className="h-3.5 w-3.5" /> New
        </Button>
      )
    } else if (lockedTab === 'roles') {
      setMobileHeaderAction(
        <Button variant="primary" size="sm" onClick={() => setRoleModal({ open: true, editing: null })}>
          <Plus className="h-3.5 w-3.5" /> New
        </Button>
      )
    } else if (lockedTab === 'clients') {
      setMobileHeaderAction(
        <Button variant="primary" size="sm" onClick={() => setClientModal({ open: true, editing: null, prefill: null })}>
          <Plus className="h-3.5 w-3.5" /> Add
        </Button>
      )
    } else if (lockedTab === 'plugins') {
      setMobileHeaderAction(
        <Button
          variant="primary"
          size="sm"
          onClick={async () => {
            await api('/api/plugins/reload', { method: 'POST' })
            await refreshAll()
            toast('Reloaded plugins')
          }}
        >
          <RefreshCw className="h-3.5 w-3.5" /> Reload
        </Button>
      )
    }
    return () => setMobileHeaderAction(null)
  }, [embedded, lockedTab, refreshAll, setMobileHeaderAction, toast])

  return (
    <div className={embedded ? 'space-y-3.5' : 'mx-auto w-full max-w-7xl space-y-5 p-5'}>
      {/* Action bar (hidden on mobile when locked to commands/roles since + New lives in the top bar) */}
      <div
        className={`${
          embedded && (lockedTab === 'commands' || lockedTab === 'roles') ? 'hidden md:flex' : 'flex'
        } flex-wrap items-center justify-between gap-2`}
      >
        {!lockedTab ? (
          <div className="inline-flex max-w-full overflow-x-auto rounded-xl border border-slate-800 bg-[#0d131d] p-1">
            {(
              [
                ['commands', `Commands (${commands.length})`, <Terminal className="h-3.5 w-3.5" />],
                ['roles', `Roles (${roles.length})`, <Shield className="h-3.5 w-3.5" />],
                ['clients', `Clients (${clients.length})`, <Users className="h-3.5 w-3.5" />],
                ['plugins', `Plugins (${plugins.handlers.length})`, <Code2 className="h-3.5 w-3.5" />],
              ] as const
            ).map(([id, label, icon]) => (
              <button
                key={id}
                type="button"
                onClick={() => setSubTab(id)}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all cursor-pointer ${
                  subTab === id
                    ? 'bg-sky-600 text-white shadow-sm'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {icon}
                {label}
              </button>
            ))}
          </div>
        ) : (
          <div />
        )}

        <div className="flex flex-wrap items-center gap-1.5">
          {subTab === 'commands' && (
            <Button variant="primary" size="xs" onClick={() => setCmdModal({ open: true, editing: null })}>
              <Plus className="h-3.5 w-3.5" /> New Command
            </Button>
          )}
          {subTab === 'roles' && (
            <Button variant="primary" size="xs" onClick={() => setRoleModal({ open: true, editing: null })}>
              <Plus className="h-3.5 w-3.5" /> New Role
            </Button>
          )}
          {subTab === 'clients' && (
            <>
              <Button size="xs" onClick={() => setImportUriOpen(true)} title="Import meshcore:// URI">
                <QrCode className="h-3.5 w-3.5" /> URI
              </Button>
              <Button size="xs" onClick={openRadioContacts} title="Import from Companion Radio">
                <Download className="h-3.5 w-3.5" /> Radio
              </Button>
              <Button
                variant="primary"
                size="xs"
                onClick={() => setClientModal({ open: true, editing: null, prefill: null })}
              >
                <Plus className="h-3.5 w-3.5" /> Add
              </Button>
            </>
          )}
          {subTab === 'plugins' && (
            <>
              <Button size="xs" onClick={() => setNewPluginOpen(true)}>
                <Plus className="h-3.5 w-3.5" /> New File
              </Button>
              <Button
                variant="primary"
                size="xs"
                onClick={async () => {
                  await api('/api/plugins/reload', { method: 'POST' })
                  await refreshAll()
                  toast('Reloaded plugins')
                }}
              >
                <RefreshCw className="h-3.5 w-3.5" /> Reload
              </Button>
            </>
          )}
        </div>
      </div>

      {/* COMMANDS LIST (clean iOS grouped rows — tap row to edit/test/delete) */}
      {subTab === 'commands' && (
        <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#101722] divide-y divide-slate-800/70">
          {commands.map((c) => {
            const meta = actionTypeMeta(c.action_type)
            const roleStr = c.roles.map((r) => r.name).join(', ')
            const subline = [c.description || summarizeCommand(c), roleStr, c.requires_confirmation ? '2-step' : '']
              .filter(Boolean)
              .join(' · ')
            return (
              <div key={c.id} className="flex items-center gap-3 px-3.5 py-2.5 transition-colors hover:bg-slate-800/35">
                <button
                  type="button"
                  onClick={() => setCmdModal({ open: true, editing: c })}
                  className="flex min-w-0 flex-1 items-center gap-3 text-left cursor-pointer"
                >
                  <span
                    className={`grid h-8 w-8 shrink-0 place-items-center rounded-xl transition-opacity ${meta.bg} ${
                      c.enabled ? 'opacity-100' : 'opacity-35'
                    }`}
                    title={meta.label}
                  >
                    {meta.icon}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className={`truncate font-mono text-sm font-semibold ${c.enabled ? 'text-white' : 'text-slate-500'}`}>
                      {prefix + c.name}
                    </div>
                    <div className="truncate text-xs text-slate-400">{subline || meta.label}</div>
                  </div>
                </button>
                <div className="flex shrink-0 items-center gap-2">
                  <Switch
                    checked={c.enabled}
                    onChange={async (val) => {
                      await api(`/api/commands/${c.id}`, {
                        method: 'PUT',
                        body: JSON.stringify({ enabled: val }),
                      })
                      await refreshAll()
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setCmdModal({ open: true, editing: c })}
                    aria-label={`Edit ${c.name}`}
                    className="p-0.5 text-slate-600 hover:text-slate-300 cursor-pointer"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )
          })}
          {commands.length === 0 && (
            <div className="px-4 py-10 text-center text-xs text-slate-500">No commands yet. Tap New to add one.</div>
          )}
        </div>
      )}

      {/* ROLES: Mobile-friendly expandable permission checklists + Desktop 2D matrix */}
      {subTab === 'roles' && (
        <div className="space-y-4">
          {/* Mobile Role Checklists (zero horizontal scrolling) */}
          <div className="space-y-2.5 md:hidden">
            {roles.map((r) => {
              const isOpen = expandedRoleId === r.id
              return (
                <div
                  key={r.id}
                  className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#101722]"
                >
                  <button
                    type="button"
                    onClick={() => setExpandedRoleId(isOpen ? null : r.id)}
                    className="flex w-full items-center justify-between gap-2 px-4 py-3 text-left cursor-pointer"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-white">{r.name}</span>
                        <Badge tone="neutral">{r.command_ids.length} cmds</Badge>
                      </div>
                      <p className="mt-0.5 truncate text-xs text-slate-400">
                        {r.description || `${r.client_count} client${r.client_count === 1 ? '' : 's'}`}
                      </p>
                    </div>
                    <ChevronDown
                      className={`h-4 w-4 shrink-0 text-slate-500 transition-transform ${isOpen ? 'rotate-180' : ''}`}
                    />
                  </button>
                  {isOpen && (
                    <div className="border-t border-slate-800/80">
                      <div className="divide-y divide-slate-800/60">
                        {commands.map((c) => {
                          const granted = r.command_ids.includes(c.id)
                          return (
                            <div key={c.id} className="flex min-h-[48px] items-center justify-between gap-3 px-4 py-2">
                              <div className="min-w-0">
                                <span className="font-mono text-xs font-semibold text-slate-100">{prefix + c.name}</span>
                                <span className="ml-2 text-[11px] text-slate-500">{c.action_type}</span>
                              </div>
                              <Switch checked={granted} onChange={() => void toggleRoleCommand(r, c.id)} />
                            </div>
                          )
                        })}
                      </div>
                      <div className="flex items-center justify-end gap-2 border-t border-slate-800/80 bg-[#0b1018] px-3.5 py-2.5">
                        <Button size="xs" onClick={() => setRoleModal({ open: true, editing: r })}>
                          <Edit3 className="h-3.5 w-3.5" /> Edit
                        </Button>
                        <ConfirmButton
                          label="Delete"
                          onConfirm={async () => {
                            await api(`/api/roles/${r.id}`, { method: 'DELETE' })
                            await refreshAll()
                            toast(`Deleted role '${r.name}'`)
                          }}
                        />
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </div>

          {/* Desktop 2D Permission Matrix */}
          <Card className="hidden overflow-hidden md:block">
            <div className="border-b border-slate-800 px-5 py-3.5">
              <h2 className="text-sm font-semibold text-white">Role × Command Permission Matrix</h2>
              <p className="text-xs text-slate-400">
                Click any cell to grant or revoke a command for a role immediately.
              </p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 bg-[#0b1018]">
                  <tr>
                    <th className="px-4 py-3 text-[11px] uppercase tracking-wider text-slate-400">Command</th>
                    {roles.map((r) => (
                      <th key={r.id} className="px-4 py-3 text-center">
                        <div className="font-semibold text-white">{r.name}</div>
                        <div className="text-[10px] font-normal text-slate-500">
                          {r.client_count} client{r.client_count === 1 ? '' : 's'}
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {commands.map((c) => (
                    <tr key={c.id} className="hover:bg-slate-800/25">
                      <td className="px-4 py-2.5">
                        <span className="font-mono font-semibold text-slate-100">{prefix + c.name}</span>
                        <span className="ml-2 text-slate-500">{c.action_type}</span>
                      </td>
                      {roles.map((r) => {
                        const granted = r.command_ids.includes(c.id)
                        return (
                          <td key={r.id} className="px-4 py-2.5 text-center">
                            <button
                              type="button"
                              onClick={() => toggleRoleCommand(r, c.id)}
                              className={`inline-flex h-7 w-7 items-center justify-center rounded-lg border transition-all cursor-pointer ${
                                granted
                                  ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-300'
                                  : 'border-slate-800 bg-[#090d14] text-slate-700 hover:border-slate-600'
                              }`}
                            >
                              {granted && <Check className="h-4 w-4" />}
                            </button>
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="hidden gap-3 md:grid md:grid-cols-2 lg:grid-cols-3">
            {roles.map((r) => (
              <Card key={r.id} className="flex flex-col justify-between gap-3 p-4">
                <div>
                  <div className="flex items-center justify-between">
                    <h3 className="text-sm font-semibold text-white">{r.name}</h3>
                    <Badge tone="neutral">{r.client_count} clients</Badge>
                  </div>
                  <p className="mt-1 text-xs text-slate-400">{r.description || 'No description'}</p>
                </div>
                <div className="flex justify-end gap-2">
                  <Button size="xs" onClick={() => setRoleModal({ open: true, editing: r })}>
                    <Edit3 className="h-3 w-3" /> Edit
                  </Button>
                  <ConfirmButton
                    label="Delete"
                    onConfirm={async () => {
                      await api(`/api/roles/${r.id}`, { method: 'DELETE' })
                      await refreshAll()
                      toast(`Deleted role '${r.name}'`)
                    }}
                  />
                </div>
              </Card>
            ))}
          </div>
        </div>
      )}

      {/* CLIENTS LIST (consistent grouped inset rows) */}
      {subTab === 'clients' && (
        <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#101722] divide-y divide-slate-800/70">
          {clients.map((cl) => (
            <div key={cl.id} className="flex items-start gap-3 px-3.5 py-3">
              <div className="pt-0.5 shrink-0">
                <Switch
                  checked={cl.enabled}
                  onChange={async (val) => {
                    await api(`/api/clients/${cl.id}`, {
                      method: 'PUT',
                      body: JSON.stringify({ enabled: val }),
                    })
                    await refreshAll()
                  }}
                />
              </div>
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-semibold text-white">{cl.name}</span>
                  {cl.last_snr != null && (
                    <span className="shrink-0 font-mono text-[10px] text-slate-400">{cl.last_snr.toFixed(1)}dB</span>
                  )}
                </div>
                <div className="font-mono text-xs text-slate-400" title={cl.public_key}>
                  {formatKeyShort(cl.public_key)}
                </div>
                {cl.roles.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {cl.roles.map((r) => (
                      <Badge key={r.id} tone="sky">{r.name}</Badge>
                    ))}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <Button size="xs" title="Edit Client" onClick={() => setClientModal({ open: true, editing: cl })}>
                  <Edit3 className="h-3.5 w-3.5" />
                </Button>
                <ConfirmButton
                  label={<Trash2 className="h-3.5 w-3.5" />}
                  onConfirm={async () => {
                    await api(`/api/clients/${cl.id}`, { method: 'DELETE' })
                    await refreshAll()
                    toast(`Deleted '${cl.name}'`)
                  }}
                />
              </div>
            </div>
          ))}
          {clients.length === 0 && (
            <div className="px-4 py-10 text-center text-xs text-slate-500">
              No clients registered yet. Add manually, import from radio, or paste a <code>meshcore://</code> URI.
            </div>
          )}
        </div>
      )}

      {/* PLUGINS TAB */}
      {subTab === 'plugins' && (
        <div className="space-y-4">
          {plugins.errors.length > 0 && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
              {plugins.errors.map((e) => (
                <div key={e.file}>
                  <strong>{e.file}:</strong> {e.error}
                </div>
              ))}
            </div>
          )}

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">Plugin Files</h3>
                <span className="font-mono text-[10px] text-slate-500">{plugins.plugins_dir}</span>
              </div>
              <div className="space-y-1">
                {plugins.files.map((f) => (
                  <button
                    key={f.name}
                    type="button"
                    onClick={() => loadPluginFile(f.name)}
                    className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                      activeFile === f.name
                        ? 'border-sky-500/50 bg-sky-500/12 text-white'
                        : 'border-slate-800 bg-[#0b1018] text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <span className="flex items-center gap-2 font-mono">
                      <FileCode className="h-3.5 w-3.5 text-sky-400" />
                      {f.name}
                    </span>
                    <Badge tone="neutral">{f.handlers.length} fn</Badge>
                  </button>
                ))}
              </div>
              <div className="border-t border-slate-800 pt-3">
                <h4 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Loaded Handlers
                </h4>
                <div className="space-y-1.5">
                  {plugins.handlers.map((h) => (
                    <div key={h.id} className="rounded-lg border border-slate-800/80 bg-[#090d14] px-2.5 py-2 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-mono font-semibold text-sky-300">{h.id}</span>
                        <Badge tone="neutral">{h.is_async ? 'async' : 'sync'}</Badge>
                      </div>
                      {h.description && <div className="mt-0.5 text-[11px] text-slate-400">{h.description}</div>}
                    </div>
                  ))}
                </div>
              </div>
            </Card>

            <Card className="flex flex-col p-4 lg:col-span-2">
              <div className="mb-3 flex items-center justify-between">
                <span className="font-mono text-sm font-semibold text-white">{activeFile || 'No file selected'}</span>
                <div className="flex items-center gap-2">
                  {activeFile && (
                    <ConfirmButton
                      label="Delete File"
                      onConfirm={async () => {
                        await api(`/api/plugins/files/${encodeURIComponent(activeFile)}`, { method: 'DELETE' })
                        setActiveFile('')
                        setFileCode('')
                        await refreshAll()
                        toast(`Deleted ${activeFile}`)
                      }}
                    />
                  )}
                  <Button
                    variant="primary"
                    size="xs"
                    disabled={!activeFile}
                    onClick={async () => {
                      await api(`/api/plugins/files/${encodeURIComponent(activeFile)}`, {
                        method: 'PUT',
                        body: JSON.stringify({ content: fileCode }),
                      })
                      await refreshAll()
                      toast(`Saved & reloaded ${activeFile}`)
                    }}
                  >
                    <Save className="h-3.5 w-3.5" /> Save &amp; Reload
                  </Button>
                </div>
              </div>
              <textarea
                rows={20}
                spellCheck={false}
                className={`${textareaCls} flex-1 font-mono text-xs leading-relaxed`}
                value={fileCode}
                onChange={(e) => setFileCode(e.target.value)}
              />
            </Card>
          </div>
        </div>
      )}

      {/* MODALS */}
      <CommandBuilderModal
        open={cmdModal.open}
        editing={cmdModal.editing}
        roles={roles}
        builtins={status?.builtins || {}}
        haActions={status?.ha_actions || {}}
        plugins={plugins.handlers}
        onClose={() => setCmdModal({ open: false, editing: null })}
        onTest={(c) => {
          setCmdModal({ open: false, editing: null })
          setTestModal(c)
        }}
        onDelete={async (c) => {
          await api(`/api/commands/${c.id}`, { method: 'DELETE' })
          setCmdModal({ open: false, editing: null })
          await refreshAll()
          toast(`Deleted '${c.name}'`)
        }}
        onSaved={async () => {
          setCmdModal({ open: false, editing: null })
          await refreshAll()
        }}
      />

      <CommandTestModal command={testModal} clients={clients} onClose={() => setTestModal(null)} />

      <RoleModal
        open={roleModal.open}
        editing={roleModal.editing}
        commands={commands}
        onClose={() => setRoleModal({ open: false, editing: null })}
        onSaved={async () => {
          setRoleModal({ open: false, editing: null })
          await refreshAll()
        }}
      />

      <ClientModal
        open={clientModal.open}
        editing={clientModal.editing}
        prefill={clientModal.prefill}
        roles={roles}
        onClose={() => setClientModal({ open: false, editing: null, prefill: null })}
        onSaved={async () => {
          setClientModal({ open: false, editing: null, prefill: null })
          await refreshAll()
        }}
      />

      {/* Import Radio Contacts Modal */}
      <Modal
        open={importContactsOpen}
        onClose={() => setImportContactsOpen(false)}
        title="Import Radio Contacts"
        subtitle="Contacts synced from your connected MeshCore companion"
      >
        {radioContacts.length === 0 ? (
          <p className="py-6 text-center text-sm text-slate-400">No contacts reported by radio.</p>
        ) : (
          <div className="divide-y divide-slate-800">
            {radioContacts.map((c) => (
              <div key={c.public_key} className="flex items-center justify-between gap-3 py-2.5 text-xs">
                <div>
                  <div className="font-semibold text-white">{c.adv_name || '(unnamed)'}</div>
                  <div className="font-mono text-slate-400">{c.pubkey_prefix}</div>
                </div>
                {c.registered ? (
                  <Badge tone="ok">Registered ({c.client_name})</Badge>
                ) : (
                  <Button
                    size="xs"
                    variant="primary"
                    onClick={() => {
                      setImportContactsOpen(false)
                      setClientModal({
                        open: true,
                        editing: null,
                        prefill: {
                          name: c.adv_name || `Node-${c.pubkey_prefix.slice(0, 6)}`,
                          public_key: c.public_key,
                          notes: `Imported from ${c.source}`,
                        },
                      })
                    }}
                  >
                    Import
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Import meshcore:// URI Modal */}
      <Modal open={importUriOpen} onClose={() => setImportUriOpen(false)} title="Import meshcore:// Contact URI">
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            try {
              await api('/api/radio/import-uri', { method: 'POST', body: JSON.stringify({ uri: uriInput.trim() }) })
              toast('Imported contact onto companion radio')
              setImportUriOpen(false)
              setUriInput('')
              await refreshAll()
            } catch (err) {
              toast(err instanceof Error ? err.message : 'Import failed', 'err')
            }
          }}
          className="space-y-4"
        >
          <div>
            <label className={labelCls}>meshcore:// URI</label>
            <textarea
              rows={3}
              className={`${textareaCls} font-mono text-xs`}
              value={uriInput}
              onChange={(e) => setUriInput(e.target.value)}
              placeholder="meshcore://..."
              required
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setImportUriOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Import to Radio</Button>
          </div>
        </form>
      </Modal>

      {/* New Plugin File Modal */}
      <Modal open={newPluginOpen} onClose={() => setNewPluginOpen(false)} title="New Python Plugin File">
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            const clean = newPluginName.trim().endsWith('.py') ? newPluginName.trim() : `${newPluginName.trim()}.py`
            const boilerplate = `"""Custom MeshCore command plugin."""\n\nfrom mesh_gateway.plugins import PluginContext, command_handler\n\n\n@command_handler("hello", "Custom greeting handler")\ndef hello(ctx: PluginContext) -> str:\n    return f"Hello {ctx.sender_name}! Args: {ctx.args or '(none)'}"\n`
            try {
              await api(`/api/plugins/files/${encodeURIComponent(clean)}`, {
                method: 'PUT',
                body: JSON.stringify({ content: boilerplate }),
              })
              setNewPluginOpen(false)
              setNewPluginName('')
              await refreshAll()
              await loadPluginFile(clean)
              toast(`Created ${clean}`)
            } catch (err) {
              toast(err instanceof Error ? err.message : 'Failed creating plugin', 'err')
            }
          }}
          className="space-y-4"
        >
          <div>
            <label className={labelCls}>Filename</label>
            <input
              className={`${inputCls} font-mono`}
              value={newPluginName}
              onChange={(e) => setNewPluginName(e.target.value)}
              placeholder="home_ops.py"
              required
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setNewPluginOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Create File</Button>
          </div>
        </form>
      </Modal>
    </div>
  )
}

/* ---------- Command Builder Modal ---------- */
function CommandBuilderModal({
  open,
  editing,
  roles,
  builtins,
  haActions,
  plugins,
  onClose,
  onTest,
  onDelete,
  onSaved,
}: {
  open: boolean
  editing: CommandItem | null
  roles: Role[]
  builtins: Record<string, string>
  haActions: Record<string, { label: string }>
  plugins: { id: string; description: string; file: string }[]
  onClose: () => void
  onTest: (c: CommandItem) => void
  onDelete: (c: CommandItem) => Promise<void>
  onSaved: () => Promise<void>
}) {
  const { toast } = useGateway()
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [type, setType] = useState<ActionType>('homeassistant')
  const [enabled, setEnabled] = useState(true)
  const [replyEnabled, setReplyEnabled] = useState(true)
  const [cooldown, setCooldown] = useState(0)
  const [requiresConfirm, setRequiresConfirm] = useState(false)
  const [argAllowed, setArgAllowed] = useState('')
  const [argRegex, setArgRegex] = useState('')
  const [selectedRoles, setSelectedRoles] = useState<Set<number>>(new Set())

  // Shell
  const [shellCmd, setShellCmd] = useState('')
  const [shellCwd, setShellCwd] = useState('/config')
  const [shellTimeout, setShellTimeout] = useState(15)
  const [shellUseShell, setShellUseShell] = useState(true)
  const [shellAllowArgs, setShellAllowArgs] = useState(false)

  // Template / Builtin / Plugin
  const [tplText, setTplText] = useState('')
  const [builtinHandler, setBuiltinHandler] = useState('ping')
  const [pluginHandler, setPluginHandler] = useState('')

  // Home Assistant
  const [haOp, setHaOp] = useState<'get_entity' | 'command_ack'>('get_entity')
  const [haRows, setHaRows] = useState<{ entity_id: string; label: string; attribute: string }[]>([
    { entity_id: '', label: '', attribute: '' },
  ])
  const [haIncludeName, setHaIncludeName] = useState(true)
  const [haSep, setHaSep] = useState(' | ')
  const [haTarget, setHaTarget] = useState('')
  const [haAction, setHaAction] = useState('toggle')
  const [haAck, setHaAck] = useState('')
  const [haReadback, setHaReadback] = useState(true)
  const [haEntities, setHaEntities] = useState<HaEntity[]>([])
  const [haStatusMsg, setHaStatusMsg] = useState('')

  useEffect(() => {
    if (!open) return
    const cfg = (editing?.config || {}) as Record<string, unknown>
    setName(editing?.name || '')
    setDesc(editing?.description || '')
    setType(editing?.action_type || 'homeassistant')
    setEnabled(editing?.enabled ?? true)
    setReplyEnabled(editing?.reply_enabled ?? true)
    setCooldown(editing?.cooldown_seconds ?? 0)
    setRequiresConfirm(editing?.requires_confirmation ?? false)
    setArgAllowed(editing?.arg_allowed_values || '')
    setArgRegex(editing?.arg_validation_regex || '')
    setSelectedRoles(new Set(editing?.role_ids || []))

    setShellCmd(String(cfg.command || ''))
    setShellCwd(String(cfg.cwd || '/config'))
    setShellTimeout(Number(cfg.timeout_seconds ?? 15))
    setShellUseShell(cfg.shell !== false)
    setShellAllowArgs(Boolean(cfg.allow_args))

    setTplText(String(cfg.text || ''))
    setBuiltinHandler(String(cfg.handler || 'ping'))
    setPluginHandler(String(cfg.plugin || plugins[0]?.id || ''))

    setHaOp(cfg.operation === 'command_ack' ? 'command_ack' : 'get_entity')
    const rawEnts = Array.isArray(cfg.entities) ? cfg.entities : []
    setHaRows(
      rawEnts.length
        ? rawEnts.map((e: { entity_id?: string; label?: string; attribute?: string }) => ({
            entity_id: e.entity_id || '',
            label: e.label || '',
            attribute: e.attribute || '',
          }))
        : [{ entity_id: '', label: '', attribute: '' }]
    )
    setHaIncludeName(cfg.include_name !== false)
    setHaSep(String(cfg.separator ?? ' | '))
    setHaTarget(String(cfg.entity_id || ''))
    setHaAction(String(cfg.action || 'toggle'))
    setHaAck(String(cfg.ack_text || ''))
    setHaReadback(cfg.read_back_state !== false)
    setShowAdvanced(
      Boolean(
        editing?.requires_confirmation ||
          editing?.arg_allowed_values ||
          editing?.arg_validation_regex ||
          (editing?.cooldown_seconds ?? 0) > 0
      )
    )
    setHaPickerOpen(false)
    setHaPickerSearch('')
    setHaPickerDomain('')
  }, [open, editing, plugins])

  const [showAdvanced, setShowAdvanced] = useState(false)
  const [haPickerOpen, setHaPickerOpen] = useState(false)
  const [haPickerSearch, setHaPickerSearch] = useState('')
  const [haPickerDomain, setHaPickerDomain] = useState('')

  async function loadHaEntities(force = false) {
    setHaStatusMsg('Loading HA entities…')
    try {
      const res = await api<{ entities: HaEntity[] }>(`/api/ha/entities${force ? '?refresh=true' : ''}`)
      setHaEntities(res.entities)
      setHaStatusMsg(`${res.entities.length} HA entities ready`)
    } catch (err) {
      setHaStatusMsg(err instanceof Error ? err.message : 'HA not configured')
    }
  }

  // Auto-load HA entities as soon as Home Assistant action is opened
  useEffect(() => {
    if (open && type === 'homeassistant' && haEntities.length === 0) {
      void loadHaEntities(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, type])

  const filteredHaEntities = haEntities
    .filter((e) => {
      if (haPickerDomain && e.domain !== haPickerDomain) return false
      const q = haPickerSearch.trim().toLowerCase()
      if (!q) return true
      return `${e.entity_id} ${e.friendly_name}`.toLowerCase().includes(q)
    })
    .slice(0, 30)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    let config: Record<string, unknown> = {}
    if (type === 'shell') {
      config = {
        command: shellCmd.trim(),
        cwd: shellCwd.trim() || '/config',
        timeout_seconds: shellTimeout,
        shell: shellUseShell,
        allow_args: shellAllowArgs,
        max_output_chars: 600,
      }
    } else if (type === 'template') {
      config = { text: tplText }
    } else if (type === 'builtin') {
      config = { handler: builtinHandler }
    } else if (type === 'plugin') {
      config = { plugin: pluginHandler, timeout_seconds: 15 }
    } else if (type === 'homeassistant') {
      config =
        haOp === 'command_ack'
          ? {
              operation: 'command_ack',
              entity_id: haTarget.trim(),
              action: haAction,
              ack_text: haAck.trim(),
              read_back_state: haReadback,
            }
          : {
              operation: 'get_entity',
              entities: haRows.filter((r) => r.entity_id.trim()),
              include_name: haIncludeName,
              separator: haSep,
            }
    }

    const payload = {
      name: name.trim().toLowerCase(),
      description: desc.trim(),
      action_type: type,
      config,
      enabled,
      reply_enabled: replyEnabled,
      cooldown_seconds: cooldown,
      requires_confirmation: requiresConfirm,
      arg_allowed_values: argAllowed.trim(),
      arg_validation_regex: argRegex.trim(),
      role_ids: Array.from(selectedRoles),
    }

    try {
      if (editing) {
        await api(`/api/commands/${editing.id}`, { method: 'PUT', body: JSON.stringify(payload) })
        toast(`Updated command '${payload.name}'`)
      } else {
        await api('/api/commands', { method: 'POST', body: JSON.stringify(payload) })
        toast(`Created command '${payload.name}'`)
      }
      await onSaved()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Save failed', 'err')
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={editing ? `!${editing.name}` : 'New Command'}>
      <form onSubmit={handleSubmit} className="space-y-4">
        {/* Basics (clean inset rows — no 5-card grid!) */}
        <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1018] divide-y divide-slate-800/70">
          <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
            <span className="text-sm text-slate-200">Action Type</span>
            <select
              className={selectRowCls}
              value={type}
              onChange={(e) => setType(e.target.value as ActionType)}
            >
              <option value="homeassistant">Home Assistant</option>
              <option value="shell">Shell Script</option>
              <option value="plugin">Python Plugin</option>
              <option value="template">Template</option>
              <option value="builtin">Built-in</option>
            </select>
          </div>
          <div className="space-y-1.5 px-3.5 py-3">
            <label className="block text-xs font-medium text-slate-400">Command Name</label>
            <input
              className={`${inputCls} font-mono`}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. temp or lockdoor"
              required
            />
          </div>
          <div className="space-y-1.5 px-3.5 py-3">
            <label className="block text-xs font-medium text-slate-400">Description</label>
            <input
              className={inputCls}
              value={desc}
              onChange={(e) => setDesc(e.target.value)}
              placeholder="Short description shown in !help"
            />
          </div>
        </div>

        {/* Action Configuration */}
        <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1018] divide-y divide-slate-800/70">
          {type === 'homeassistant' && (
            <>
              <div className="space-y-2.5 px-3.5 py-3">
                <div className="grid grid-cols-2 gap-1 rounded-xl border border-slate-800 bg-[#090d14] p-1">
                  <button
                    type="button"
                    onClick={() => setHaOp('get_entity')}
                    className={`rounded-lg py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
                      haOp === 'get_entity' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    Read Entity
                  </button>
                  <button
                    type="button"
                    onClick={() => setHaOp('command_ack')}
                    className={`rounded-lg py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
                      haOp === 'command_ack' ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    Run Action
                  </button>
                </div>

                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-[11px] text-slate-400">{haStatusMsg || 'Home Assistant'}</span>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <Button type="button" size="xs" onClick={() => setHaPickerOpen((v) => !v)}>
                      <Search className="h-3.5 w-3.5" /> {haPickerOpen ? 'Close' : 'Pick Entity'}
                    </Button>
                    <Button type="button" size="xs" title="Refresh HA" onClick={() => loadHaEntities(true)}>
                      <RefreshCw className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>

                {haPickerOpen && (
                  <div className="mc-pop-in space-y-2 rounded-xl border border-slate-700/80 bg-[#090d14] p-2.5">
                    <input
                      className={inputCls}
                      value={haPickerSearch}
                      onChange={(e) => setHaPickerSearch(e.target.value)}
                      placeholder="Search entity…"
                    />
                    <div className="flex gap-1 overflow-x-auto pb-0.5">
                      {['', 'sensor', 'binary_sensor', 'light', 'switch', 'lock', 'climate', 'cover'].map((dom) => (
                        <button
                          key={dom || 'all'}
                          type="button"
                          onClick={() => setHaPickerDomain(dom)}
                          className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium cursor-pointer ${
                            haPickerDomain === dom
                              ? 'bg-sky-600 text-white'
                              : 'bg-slate-800/80 text-slate-400 hover:text-slate-200'
                          }`}
                        >
                          {dom || 'All'}
                        </button>
                      ))}
                    </div>
                    <div className="max-h-44 divide-y divide-slate-800/60 overflow-y-auto rounded-lg border border-slate-800">
                      {filteredHaEntities.map((ent) => (
                        <button
                          key={ent.entity_id}
                          type="button"
                          onClick={() => {
                            if (haOp === 'command_ack') {
                              setHaTarget(ent.entity_id)
                            } else {
                              setHaRows((prev) => {
                                const emptyIdx = prev.findIndex((r) => !r.entity_id.trim())
                                if (emptyIdx >= 0) {
                                  return prev.map((r, i) =>
                                    i === emptyIdx ? { ...r, entity_id: ent.entity_id, label: r.label || ent.friendly_name } : r
                                  )
                                }
                                return [...prev, { entity_id: ent.entity_id, label: ent.friendly_name, attribute: '' }]
                              })
                            }
                            setHaPickerOpen(false)
                          }}
                          className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-slate-800/60 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <div className="truncate font-medium text-slate-100">{ent.friendly_name}</div>
                            <div className="truncate font-mono text-[10px] text-slate-500">{ent.entity_id}</div>
                          </div>
                          <span className="shrink-0 font-mono text-[11px] text-sky-300">
                            {ent.state}
                            {ent.unit ? ` ${ent.unit}` : ''}
                          </span>
                        </button>
                      ))}
                      {filteredHaEntities.length === 0 && (
                        <div className="p-3 text-center text-xs text-slate-500">No matching entities.</div>
                      )}
                    </div>
                  </div>
                )}
              </div>

              {haOp === 'get_entity' ? (
                <>
                  {haRows.map((row, idx) => (
                    <div key={idx} className="space-y-2 px-3.5 py-3">
                      <div className="flex items-center gap-2">
                        <input
                          className={`${inputCls} font-mono`}
                          value={row.entity_id}
                          onChange={(e) =>
                            setHaRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, entity_id: e.target.value } : r))
                            )
                          }
                          placeholder="sensor.living_room_temp"
                        />
                        {haRows.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setHaRows((prev) => prev.filter((_, i) => i !== idx))}
                            aria-label="Remove entity"
                            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-rose-500/35 bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 cursor-pointer"
                          >
                            <X className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          className={inputCls}
                          value={row.label}
                          onChange={(e) =>
                            setHaRows((prev) => prev.map((r, i) => (i === idx ? { ...r, label: e.target.value } : r)))
                          }
                          placeholder="Label (optional)"
                        />
                        <input
                          className={`${inputCls} font-mono`}
                          value={row.attribute}
                          onChange={(e) =>
                            setHaRows((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, attribute: e.target.value } : r))
                            )
                          }
                          placeholder="Attribute (opt)"
                        />
                      </div>
                    </div>
                  ))}
                  <div className="flex items-center justify-between px-3.5 py-2.5">
                    <Button
                      type="button"
                      size="xs"
                      onClick={() => setHaRows((prev) => [...prev, { entity_id: '', label: '', attribute: '' }])}
                    >
                      <Plus className="h-3.5 w-3.5" /> Add Entity
                    </Button>
                    <Switch checked={haIncludeName} onChange={setHaIncludeName} label="Labels" />
                  </div>
                </>
              ) : (
                <>
                  <div className="space-y-1.5 px-3.5 py-3">
                    <label className="block text-xs font-medium text-slate-400">Entity ID</label>
                    <input
                      className={`${inputCls} font-mono`}
                      value={haTarget}
                      onChange={(e) => setHaTarget(e.target.value)}
                      placeholder="lock.front_door or light.porch"
                    />
                  </div>
                  <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                    <span className="text-sm text-slate-200">Action</span>
                    <select className={selectRowCls} value={haAction} onChange={(e) => setHaAction(e.target.value)}>
                      {Object.entries(haActions).map(([k, v]) => (
                        <option key={k} value={k}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                    <span className="text-sm text-slate-200">Read back state</span>
                    <Switch checked={haReadback} onChange={setHaReadback} />
                  </div>
                </>
              )}
            </>
          )}

          {type === 'shell' && (
            <>
              <div className="space-y-1.5 px-3.5 py-3">
                <label className="block text-xs font-medium text-slate-400">Shell Command</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={shellCmd}
                  onChange={(e) => setShellCmd(e.target.value)}
                  placeholder="uptime -p"
                />
              </div>
              <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                <span className="text-sm text-slate-200">Allow arguments</span>
                <Switch checked={shellAllowArgs} onChange={setShellAllowArgs} />
              </div>
            </>
          )}

          {type === 'template' && (
            <div className="space-y-1.5 px-3.5 py-3">
              <label className="block text-xs font-medium text-slate-400">Reply Text</label>
              <textarea
                rows={3}
                className={textareaCls}
                value={tplText}
                onChange={(e) => setTplText(e.target.value)}
                placeholder="Hi {sender_name}!"
              />
            </div>
          )}

          {type === 'builtin' && (
            <div className="space-y-1.5 px-3.5 py-3">
              <label className="block text-xs font-medium text-slate-400">Built-in Handler</label>
              <select className={inputCls} value={builtinHandler} onChange={(e) => setBuiltinHandler(e.target.value)}>
                {Object.entries(builtins).map(([k, v]) => (
                  <option key={k} value={k}>
                    {k} — {v}
                  </option>
                ))}
              </select>
            </div>
          )}

          {type === 'plugin' && (
            <div className="space-y-1.5 px-3.5 py-3">
              <label className="block text-xs font-medium text-slate-400">Python Plugin</label>
              <select className={inputCls} value={pluginHandler} onChange={(e) => setPluginHandler(e.target.value)}>
                {plugins.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id} — {p.description || p.file}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {/* Allowed Roles */}
        <div className="space-y-2.5 rounded-2xl border border-slate-800/90 bg-[#0b1018] px-3.5 py-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-slate-400">Allowed Roles</span>
            <Switch checked={enabled} onChange={setEnabled} label="Enabled" />
          </div>
          <div className="flex flex-wrap gap-2">
            {roles.map((r) => {
              const on = selectedRoles.has(r.id)
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() =>
                    setSelectedRoles((prev) => {
                      const n = new Set(prev)
                      if (n.has(r.id)) n.delete(r.id)
                      else n.add(r.id)
                      return n
                    })
                  }
                  className={`rounded-full px-3 py-1 text-xs font-medium transition-colors cursor-pointer ${
                    on
                      ? 'bg-sky-600 text-white'
                      : 'bg-[#090d14] text-slate-400 ring-1 ring-slate-700 hover:text-slate-200'
                  }`}
                >
                  {r.name}
                </button>
              )
            })}
          </div>
        </div>

        {/* Collapsible Advanced Options */}
        <div className="overflow-hidden rounded-2xl border border-slate-800/90 bg-[#0b1018]">
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="flex min-h-[46px] w-full items-center justify-between px-3.5 text-left text-xs font-semibold text-slate-300 hover:bg-slate-800/40 cursor-pointer"
          >
            <span>Advanced</span>
            <ChevronDown className={`h-4 w-4 text-slate-500 transition-transform ${showAdvanced ? 'rotate-180' : ''}`} />
          </button>
          {showAdvanced && (
            <div className="divide-y divide-slate-800/70 border-t border-slate-800/70">
              <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                <span className="text-sm text-slate-200">Require 2-step !confirm</span>
                <Switch checked={requiresConfirm} onChange={setRequiresConfirm} />
              </div>
              <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                <span className="text-sm text-slate-200">Send reply</span>
                <Switch checked={replyEnabled} onChange={setReplyEnabled} />
              </div>
              <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                <span className="text-sm text-slate-200">Cooldown (sec)</span>
                <input
                  type="number"
                  min={0}
                  className={numInputCls}
                  value={cooldown}
                  onChange={(e) => setCooldown(Number(e.target.value) || 0)}
                />
              </div>
              <div className="space-y-1.5 px-3.5 py-3">
                <label className="block text-xs font-medium text-slate-400">Allowed First-Arg Choices</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={argAllowed}
                  onChange={(e) => setArgAllowed(e.target.value)}
                  placeholder="nginx,docker"
                />
              </div>
              <div className="space-y-1.5 px-3.5 py-3">
                <label className="block text-xs font-medium text-slate-400">Args Regex</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={argRegex}
                  onChange={(e) => setArgRegex(e.target.value)}
                  placeholder="^[a-z0-9_-]+$"
                />
              </div>
              {type === 'homeassistant' && haOp === 'get_entity' && (
                <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                  <span className="text-sm text-slate-200">Separator</span>
                  <select className={selectRowCls} value={haSep} onChange={(e) => setHaSep(e.target.value)}>
                    <option value=" | ">Pipe ( | )</option>
                    <option value=", ">Comma ( , )</option>
                    <option value={'\n'}>New line</option>
                  </select>
                </div>
              )}
              {type === 'homeassistant' && haOp === 'command_ack' && (
                <div className="space-y-1.5 px-3.5 py-3">
                  <label className="block text-xs font-medium text-slate-400">Custom Ack Reply</label>
                  <input
                    className={inputCls}
                    value={haAck}
                    onChange={(e) => setHaAck(e.target.value)}
                    placeholder="OK: {entity_name} ({action} -> {state})"
                  />
                </div>
              )}
              {type === 'shell' && (
                <>
                  <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                    <span className="text-sm text-slate-200">Run via /bin/sh</span>
                    <Switch checked={shellUseShell} onChange={setShellUseShell} />
                  </div>
                  <div className="flex min-h-[52px] items-center justify-between gap-3 px-3.5 py-2">
                    <span className="text-sm text-slate-200">Timeout (sec)</span>
                    <input
                      type="number"
                      className={numInputCls}
                      value={shellTimeout}
                      onChange={(e) => setShellTimeout(Number(e.target.value) || 15)}
                    />
                  </div>
                  <div className="space-y-1.5 px-3.5 py-3">
                    <label className="block text-xs font-medium text-slate-400">Working Directory</label>
                    <input
                      className={`${inputCls} font-mono`}
                      value={shellCwd}
                      onChange={(e) => setShellCwd(e.target.value)}
                    />
                  </div>
                </>
              )}
            </div>
          )}
        </div>

        {/* Footer: Test + Delete on left when editing, Save on right */}
        <div className="flex items-center justify-between gap-2 border-t border-slate-800 pt-3">
          <div className="flex items-center gap-1.5">
            {editing && (
              <>
                <Button type="button" size="sm" onClick={() => onTest(editing)}>
                  <Play className="h-3.5 w-3.5" /> Test
                </Button>
                <ConfirmButton
                  size="sm"
                  label={<Trash2 className="h-3.5 w-3.5" />}
                  confirmLabel="Delete?"
                  onConfirm={() => onDelete(editing)}
                />
              </>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button type="button" size="sm" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" size="sm" variant="primary">
              {editing ? 'Save' : 'Create'}
            </Button>
          </div>
        </div>
      </form>
    </Modal>
  )
}

function CommandTestModal({
  command,
  clients,
  onClose,
}: {
  command: CommandItem | null
  clients: Client[]
  onClose: () => void
}) {
  const [args, setArgs] = useState('')
  const [cid, setCid] = useState('')
  const [result, setResult] = useState<string | null>(null)
  const [running, setRunning] = useState(false)

  useEffect(() => {
    setArgs('')
    setResult(null)
  }, [command])

  async function runTest(e: React.FormEvent) {
    e.preventDefault()
    if (!command) return
    setRunning(true)
    try {
      const res = await api<{ ok: boolean; error: string | null; output: string; chunks: string[]; duration_ms: number }>(
        `/api/commands/${command.id}/test`,
        { method: 'POST', body: JSON.stringify({ args, client_id: cid ? Number(cid) : null }) }
      )
      setResult(
        [
          `Status: ${res.ok ? 'OK' : 'ERROR'} (${res.duration_ms}ms)`,
          res.error ? `Error: ${res.error}` : null,
          `Output:\n${res.output || '<empty>'}`,
          `Chunks (${res.chunks.length}):`,
          ...res.chunks.map((c, i) => `  [${i + 1}] ${c}`),
        ]
          .filter(Boolean)
          .join('\n')
      )
    } catch (err) {
      setResult(`Error: ${err instanceof Error ? err.message : 'Test failed'}`)
    } finally {
      setRunning(false)
    }
  }

  return (
    <Modal open={Boolean(command)} onClose={onClose} title={`Test Command: ${command?.name ?? ''}`} subtitle="Runs on server without transmitting over LoRa">
      <form onSubmit={runTest} className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className={labelCls}>Client Context</label>
            <select className={inputCls} value={cid} onChange={(e) => setCid(e.target.value)}>
              <option value="">Synthetic WebUI Test</option>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
          <div>
            <label className={labelCls}>Arguments</label>
            <input className={`${inputCls} font-mono`} value={args} onChange={(e) => setArgs(e.target.value)} placeholder="optional args" />
          </div>
        </div>
        <div className="flex justify-end">
          <Button type="submit" variant="primary" disabled={running}>
            <Play className="h-3.5 w-3.5" /> Run Dry Test
          </Button>
        </div>
        {result && (
          <pre className="max-h-60 overflow-auto rounded-xl border border-slate-800 bg-[#090d14] p-3 font-mono text-xs text-slate-200">
            {result}
          </pre>
        )}
      </form>
    </Modal>
  )
}

function RoleModal({
  open,
  editing,
  commands,
  onClose,
  onSaved,
}: {
  open: boolean
  editing: Role | null
  commands: CommandItem[]
  onClose: () => void
  onSaved: () => Promise<void>
}) {
  const { toast } = useGateway()
  const [name, setName] = useState('')
  const [desc, setDesc] = useState('')
  const [cmdIds, setCmdIds] = useState<Set<number>>(new Set())

  useEffect(() => {
    if (!open) return
    setName(editing?.name || '')
    setDesc(editing?.description || '')
    setCmdIds(new Set(editing?.command_ids || []))
  }, [open, editing])

  async function save(e: React.FormEvent) {
    e.preventDefault()
    try {
      const payload = { name: name.trim(), description: desc.trim(), command_ids: Array.from(cmdIds) }
      if (editing) await api(`/api/roles/${editing.id}`, { method: 'PUT', body: JSON.stringify(payload) })
      else await api('/api/roles', { method: 'POST', body: JSON.stringify(payload) })
      toast(editing ? `Updated role '${payload.name}'` : `Created role '${payload.name}'`)
      await onSaved()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Save failed', 'err')
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={editing ? `Edit Role: ${editing.name}` : 'New Role'}>
      <form onSubmit={save} className="space-y-4">
        <div>
          <label className={labelCls}>Role Name</label>
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
        <div>
          <label className={labelCls}>Description</label>
          <input className={inputCls} value={desc} onChange={(e) => setDesc(e.target.value)} />
        </div>
        <div>
          <label className={labelCls}>Granted Commands</label>
          <div className="flex flex-wrap gap-2 rounded-xl border border-slate-800 bg-[#090d14] p-3">
            {commands.map((c) => {
              const on = cmdIds.has(c.id)
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() =>
                    setCmdIds((prev) => {
                      const n = new Set(prev)
                      if (n.has(c.id)) n.delete(c.id)
                      else n.add(c.id)
                      return n
                    })
                  }
                  className={`rounded-full border px-2.5 py-1 font-mono text-xs cursor-pointer ${
                    on ? 'border-emerald-500 bg-emerald-500/20 text-emerald-200' : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {c.name}
                </button>
              )
            })}
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary">{editing ? 'Save Role' : 'Create Role'}</Button>
        </div>
      </form>
    </Modal>
  )
}

function ClientModal({
  open,
  editing,
  prefill,
  roles,
  onClose,
  onSaved,
}: {
  open: boolean
  editing: Client | null
  prefill?: { name: string; public_key: string; notes?: string } | null
  roles: Role[]
  onClose: () => void
  onSaved: () => Promise<void>
}) {
  const { toast } = useGateway()
  const [name, setName] = useState('')
  const [pubKey, setPubKey] = useState('')
  const [notes, setNotes] = useState('')
  const [enabled, setEnabled] = useState(true)
  const [roleIds, setRoleIds] = useState<Set<number>>(new Set())

  useEffect(() => {
    if (!open) return
    setName(editing?.name || prefill?.name || '')
    setPubKey(editing?.public_key || prefill?.public_key || '')
    setNotes(editing?.notes || prefill?.notes || '')
    setEnabled(editing?.enabled ?? true)
    setRoleIds(new Set(editing?.role_ids || []))
  }, [open, editing, prefill])

  async function save(e: React.FormEvent) {
    e.preventDefault()
    try {
      const payload = {
        name: name.trim(),
        public_key: pubKey.trim(),
        notes: notes.trim(),
        enabled,
        role_ids: Array.from(roleIds),
      }
      if (editing) await api(`/api/clients/${editing.id}`, { method: 'PUT', body: JSON.stringify(payload) })
      else await api('/api/clients', { method: 'POST', body: JSON.stringify(payload) })
      toast(editing ? `Updated client '${payload.name}'` : `Added client '${payload.name}'`)
      await onSaved()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Save failed', 'err')
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={editing ? `Edit Client: ${editing.name}` : 'Add Allowed Client'}>
      <form onSubmit={save} className="space-y-4">
        <div>
          <label className={labelCls}>Client Name</label>
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder="Alex-T1000E" required />
        </div>
        <div>
          <label className={labelCls}>MeshCore Public Key (64 hex chars or 12-char prefix)</label>
          <input className={`${inputCls} font-mono`} value={pubKey} onChange={(e) => setPubKey(e.target.value)} required />
        </div>
        <div>
          <label className={labelCls}>Notes</label>
          <input className={inputCls} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
        <Switch checked={enabled} onChange={setEnabled} label="Client allowed to execute commands" />
        <div>
          <label className={labelCls}>Assigned Roles</label>
          <div className="flex flex-wrap gap-2">
            {roles.map((r) => {
              const on = roleIds.has(r.id)
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() =>
                    setRoleIds((prev) => {
                      const n = new Set(prev)
                      if (n.has(r.id)) n.delete(r.id)
                      else n.add(r.id)
                      return n
                    })
                  }
                  className={`rounded-full border px-3 py-1 text-xs font-medium cursor-pointer ${
                    on ? 'border-sky-500 bg-sky-500/20 text-sky-200' : 'border-slate-700 text-slate-400'
                  }`}
                >
                  {r.name}
                </button>
              )
            })}
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary">{editing ? 'Save Client' : 'Add Client'}</Button>
        </div>
      </form>
    </Modal>
  )
}
