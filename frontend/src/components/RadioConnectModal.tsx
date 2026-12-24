import React, { useEffect, useState } from 'react'
import { Bluetooth, Loader2, Plug, RefreshCw, Unplug, Usb, Wifi } from 'lucide-react'
import { api } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { BleDeviceInfo, SerialPortInfo, TransportMode } from '../types'
import { Badge, Button, Modal, Switch, inputCls, labelCls } from './ui'

export function RadioConnectModal() {
  const { openQuickConnect, setOpenQuickConnect, settings, radio, refreshAll, toast } = useGateway()
  const [mode, setMode] = useState<TransportMode>('serial')
  const [serialPort, setSerialPort] = useState('')
  const [baudrate, setBaudrate] = useState(115200)
  const [tcpHost, setTcpHost] = useState('')
  const [tcpPort, setTcpPort] = useState(5000)
  const [bleAddress, setBleAddress] = useState('')
  const [blePin, setBlePin] = useState('')
  const [bleShowAll, setBleShowAll] = useState(false)

  const [ports, setPorts] = useState<SerialPortInfo[]>([])
  const [bleDevices, setBleDevices] = useState<BleDeviceInfo[]>([])
  const [scanning, setScanning] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!openQuickConnect || !settings) return
    setMode(settings.transport_mode)
    setSerialPort(settings.serial_port)
    setBaudrate(settings.serial_baudrate)
    setTcpHost(settings.tcp_host)
    setTcpPort(settings.tcp_port)
    setBleAddress(settings.ble_address)
    setBlePin('')
    if (settings.transport_mode === 'serial') {
      void scanUsb()
    }
  }, [openQuickConnect, settings])

  async function scanUsb() {
    setScanning(true)
    try {
      const res = await api<{ ports: SerialPortInfo[] }>('/api/radio/ports')
      setPorts(res.ports)
    } catch (err) {
      toast(err instanceof Error ? err.message : 'USB scan failed', 'err')
    } finally {
      setScanning(false)
    }
  }

  async function scanBle() {
    setScanning(true)
    toast(bleShowAll ? 'Scanning all nearby BLE devices (10s)...' : 'Scanning for MeshCore BLE radios (10s)...', 'info')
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

  async function handleSave(connectNow: boolean) {
    setBusy(true)
    try {
      const payload: Record<string, unknown> = {
        transport_mode: mode,
        serial_port: serialPort.trim(),
        serial_baudrate: baudrate,
        tcp_host: tcpHost.trim(),
        tcp_port: tcpPort,
        ble_address: bleAddress.trim(),
      }
      if (blePin.trim()) payload.ble_pin = blePin.trim()

      await api('/api/settings', { method: 'PUT', body: JSON.stringify(payload) })
      if (connectNow) {
        await api('/api/radio/connect', { method: 'POST', body: JSON.stringify({}) })
        toast(`Connected via ${mode.toUpperCase()}`)
        setOpenQuickConnect(false)
      } else {
        toast(`Saved ${mode.toUpperCase()} connection settings`)
      }
      await refreshAll()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Connection failed', 'err')
      await refreshAll()
    } finally {
      setBusy(false)
    }
  }

  async function handleDisconnect() {
    setBusy(true)
    try {
      await api('/api/radio/disconnect', { method: 'POST' })
      toast('Radio disconnected')
      await refreshAll()
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Disconnect failed', 'err')
    } finally {
      setBusy(false)
    }
  }

  const cards: { id: TransportMode; title: string; icon: React.ReactNode }[] = [
    { id: 'serial', title: 'USB', icon: <Usb className="h-3.5 w-3.5" /> },
    { id: 'tcp', title: 'TCP', icon: <Wifi className="h-3.5 w-3.5" /> },
    { id: 'ble', title: 'BLE', icon: <Bluetooth className="h-3.5 w-3.5" /> },
  ]

  return (
    <Modal
      open={openQuickConnect}
      onClose={() => setOpenQuickConnect(false)}
      title="Radio Connection"
      subtitle={radio?.connected ? `${radio.mode.toUpperCase()} · ${radio.endpoint}` : 'Select transport and connect'}
    >
      <div className="space-y-3.5">
        <div className="grid grid-cols-3 gap-1 rounded-xl border border-slate-800 bg-[#090d14] p-1">
          {cards.map((c) => {
            const active = mode === c.id
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => setMode(c.id)}
                className={`inline-flex items-center justify-center gap-1.5 rounded-lg py-1.5 text-xs font-semibold transition-all cursor-pointer ${
                  active ? 'bg-sky-600 text-white shadow-sm' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {c.icon}
                <span>{c.title}</span>
              </button>
            )
          })}
        </div>

        {mode === 'serial' && (
          <div className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1018] p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-300">Detected Serial Ports</span>
              <Button size="xs" onClick={scanUsb} disabled={scanning}>
                {scanning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                Scan USB
              </Button>
            </div>
            {ports.length > 0 ? (
              <div className="space-y-1.5">
                {ports.map((p) => (
                  <button
                    key={p.recommended_path}
                    type="button"
                    onClick={() => setSerialPort(p.recommended_path)}
                    className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                      serialPort === p.recommended_path
                        ? 'border-sky-500 bg-sky-500/15 text-white'
                        : 'border-slate-800 bg-[#090d14] text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <span className="font-mono truncate">{p.recommended_path}</span>
                    <span className="ml-2 text-slate-400 shrink-0">{p.product || p.description || p.device}</span>
                  </button>
                ))}
              </div>
            ) : (
              <p className="text-xs text-slate-500">No USB serial devices detected yet. Plug in a MeshCore USB companion and click Scan USB.</p>
            )}
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 sm:gap-2.5">
              <div className="col-span-2">
                <label className={labelCls}>Device Path</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={serialPort}
                  onChange={(e) => setSerialPort(e.target.value)}
                  placeholder="/dev/serial/by-id/... or /dev/ttyUSB0"
                />
              </div>
              <div>
                <label className={labelCls}>Baud Rate</label>
                <input
                  type="number"
                  className={`${inputCls} font-mono`}
                  value={baudrate}
                  onChange={(e) => setBaudrate(Number(e.target.value) || 115200)}
                />
              </div>
            </div>
          </div>
        )}

        {mode === 'tcp' && (
          <div className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1018] p-3.5">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 sm:gap-2.5">
              <div className="col-span-2">
                <label className={labelCls}>Host / IP Address</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={tcpHost}
                  onChange={(e) => setTcpHost(e.target.value)}
                  placeholder="192.168.1.50 or 127.0.0.1"
                />
              </div>
              <div>
                <label className={labelCls}>Port</label>
                <input
                  type="number"
                  className={`${inputCls} font-mono`}
                  value={tcpPort}
                  onChange={(e) => setTcpPort(Number(e.target.value) || 5000)}
                />
              </div>
            </div>
            <p className="text-xs text-slate-400">
              Works with Wi-Fi/Ethernet MeshCore companion firmware (default port <code className="text-slate-200">5000</code>) or TCP multiplexers like <code className="text-slate-200">coresplitter</code>.
            </p>
          </div>
        )}

        {mode === 'ble' && (
          <div className="space-y-3 rounded-xl border border-slate-800 bg-[#0b1018] p-3.5">
            <div className="flex items-center justify-between gap-2">
              <Switch checked={bleShowAll} onChange={setBleShowAll} label="Show all BLE devices" />
              <Button size="xs" onClick={scanBle} disabled={scanning}>
                {scanning ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Bluetooth className="h-3.5 w-3.5" />}
                {scanning ? 'Scanning (10s)...' : 'Scan BLE'}
              </Button>
            </div>
            {bleDevices.length > 0 && (
              <div className="max-h-40 space-y-1.5 overflow-y-auto">
                {bleDevices.map((d) => (
                  <button
                    key={d.address}
                    type="button"
                    onClick={() => setBleAddress(d.address)}
                    className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                      bleAddress === d.address
                        ? 'border-sky-500 bg-sky-500/15 text-white'
                        : 'border-slate-800 bg-[#090d14] text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center gap-2 truncate">
                      {d.is_meshcore && <Badge tone="sky">MeshCore</Badge>}
                      <span className="font-medium truncate">{d.name}</span>
                      <span className="font-mono text-slate-500">{d.address}</span>
                    </div>
                    <span className="font-mono text-slate-400 shrink-0">{d.rssi ?? '—'} dBm</span>
                  </button>
                ))}
              </div>
            )}
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <div>
                <label className={labelCls}>BLE Address (blank = auto)</label>
                <input
                  className={`${inputCls} font-mono`}
                  value={bleAddress}
                  onChange={(e) => setBleAddress(e.target.value)}
                  placeholder="AA:BB:CC:DD:EE:FF"
                />
              </div>
              <div>
                <label className={labelCls}>Pairing PIN (optional)</label>
                <input
                  type="password"
                  className={`${inputCls} font-mono`}
                  value={blePin}
                  onChange={(e) => setBlePin(e.target.value)}
                  placeholder={settings?.ble_pin_set ? 'Saved (blank to keep)' : 'e.g. 123456'}
                />
              </div>
            </div>
          </div>
        )}

        {radio?.last_error && !radio.connected && (
          <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
            Last error: {radio.last_error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
          <div>
            {radio?.connected && (
              <Button variant="danger" size="sm" onClick={handleDisconnect} disabled={busy}>
                <Unplug className="h-3.5 w-3.5" /> Disconnect
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => handleSave(false)} disabled={busy}>
              Save Mode Only
            </Button>
            <Button variant="primary" size="sm" onClick={() => handleSave(true)} disabled={busy}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plug className="h-3.5 w-3.5" />}
              Save &amp; Connect
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  )
}
