import React, { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import {
  Activity,
  ChevronUp,
  Compass,
  Crosshair,
  List,
  Loader2,
  MapPin,
  MessageSquare,
  Radar,
  Radio,
  RefreshCw,
  RotateCcw,
  Search,
  Signal,
  SlidersHorizontal,
  Trash2,
  UserPlus,
  Waypoints,
  X,
} from 'lucide-react'
import { api, formatDistanceBearing, formatKeyShort, formatLocalTime, formatTimeAgo } from '../api'
import { useGateway } from '../context/GatewayContext'
import type { DiscoveredNode, RfPacket } from '../types'
import { Badge, Button, Switch, inputCls } from '../components/ui'

const NODE_META: Record<string, { label: string; color: string }> = {
  gateway: { label: 'Gateway', color: '#22d3ee' },
  chat: { label: 'Chat / Client', color: '#38bdf8' },
  repeater: { label: 'Repeater', color: '#f59e0b' },
  room_server: { label: 'Room Server', color: '#a855f7' },
  sensor: { label: 'Sensor', color: '#22c55e' },
  unknown: { label: 'Unknown', color: '#94a3b8' },
}

const BASE_LAYERS: Record<string, { label: string; urls: { url: string; maxZoom: number }[]; attr: string }> = {
  dark: {
    label: 'Dark Ops',
    urls: [
      { url: 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}', maxZoom: 16 },
      { url: 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}', maxZoom: 16 },
    ],
    attr: 'Tiles &copy; Esri',
  },
  topo: {
    label: 'Topographic',
    urls: [{ url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', maxZoom: 19 }],
    attr: 'Tiles &copy; Esri, USGS',
  },
  street: {
    label: 'Street',
    urls: [{ url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}', maxZoom: 19 }],
    attr: 'Tiles &copy; Esri',
  },
  satellite: {
    label: 'Satellite',
    urls: [
      { url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', maxZoom: 18 },
      { url: 'https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', maxZoom: 18 },
    ],
    attr: 'Tiles &copy; Esri, Maxar',
  },
}

function markerHtml(typeName: string, isContact: boolean, freshnessCls: string, selected: boolean, size: number) {
  const c = (NODE_META[typeName] || NODE_META.unknown).color
  const stroke = selected ? '#facc15' : c
  let glyph = ''
  if (typeName === 'gateway') {
    glyph = `<polygon points="16,3 29,16 16,29 3,16" fill="#0b111a" stroke="${stroke}" stroke-width="2.4"/><polygon points="16,3 29,16 16,29 3,16" fill="${c}" fill-opacity="0.22"/><circle cx="16" cy="16" r="4.5" fill="${c}"/>`
  } else if (typeName === 'repeater') {
    glyph = `<polygon points="16,2.5 28,9.2 28,22.8 16,29.5 4,22.8 4,9.2" fill="#0b111a" stroke="${stroke}" stroke-width="2.2"/><polygon points="16,2.5 28,9.2 28,22.8 16,29.5 4,22.8 4,9.2" fill="${c}" fill-opacity="0.16"/><path d="M16 9 L16 23 M12 13 A6 6 0 0 1 20 13 M10 16 A9 9 0 0 1 22 16" stroke="${c}" stroke-width="1.9" fill="none" stroke-linecap="round"/><circle cx="16" cy="10" r="2" fill="${c}"/>`
  } else if (typeName === 'room_server') {
    glyph = `<rect x="4" y="4" width="24" height="24" rx="6" fill="#0b111a" stroke="${stroke}" stroke-width="2.2"/><rect x="4" y="4" width="24" height="24" rx="6" fill="${c}" fill-opacity="0.16"/><rect x="9" y="10" width="14" height="9" rx="2" fill="none" stroke="${c}" stroke-width="1.8"/><path d="M12 22 L15 19 L19 19" stroke="${c}" stroke-width="1.8" fill="none" stroke-linecap="round"/>`
  } else if (typeName === 'sensor') {
    glyph = `<polygon points="16,3.5 28.5,26 3.5,26" fill="#0b111a" stroke="${stroke}" stroke-width="2.2" stroke-linejoin="round"/><polygon points="16,3.5 28.5,26 3.5,26" fill="${c}" fill-opacity="0.16"/><circle cx="16" cy="19" r="3.2" fill="${c}"/>`
  } else if (typeName === 'chat') {
    glyph = `<circle cx="16" cy="16" r="12" fill="#0b111a" stroke="${stroke}" stroke-width="2.2"/><circle cx="16" cy="16" r="12" fill="${c}" fill-opacity="0.16"/><circle cx="16" cy="13" r="3.2" fill="${c}"/><path d="M10.5 22 C11.5 18.5 20.5 18.5 21.5 22" stroke="${c}" stroke-width="2" fill="none" stroke-linecap="round"/>`
  } else {
    glyph = `<circle cx="16" cy="16" r="9.5" fill="#0b111a" stroke="${stroke}" stroke-width="2.2"/><circle cx="16" cy="16" r="3.2" fill="${c}"/>`
  }
  const star =
    isContact && size >= 22
      ? `<circle cx="26" cy="6" r="4.8" fill="#090d14" stroke="#facc15" stroke-width="1.5"/><circle cx="26" cy="6" r="2.1" fill="#facc15"/>`
      : ''
  return `<div class="mc-marker ${freshnessCls} ${selected ? 'selected' : ''}" style="width:${size}px;height:${size}px;"><svg viewBox="0 0 32 32" width="${size}" height="${size}">${glyph}${star}</svg></div>`
}

function clusterHtml(items: DiscoveredNode[], size: number) {
  const counts: Record<string, number> = {}
  for (const n of items) counts[n.node_type_name] = (counts[n.node_type_name] || 0) + 1
  const total = items.length
  const r = 16
  const circ = 2 * Math.PI * r
  let offset = 0
  const arcs: string[] = []
  const order = ['repeater', 'chat', 'room_server', 'sensor', 'unknown']
  for (const t of order) {
    const cnt = counts[t] || 0
    if (!cnt) continue
    const len = (cnt / total) * circ
    const color = (NODE_META[t] || NODE_META.unknown).color
    arcs.push(
      `<circle cx="20" cy="20" r="${r}" fill="none" stroke="${color}" stroke-width="3.6" stroke-dasharray="${len.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 20 20)"/>`
    )
    offset += len
  }
  const fontSize = total >= 100 ? 11 : total >= 10 ? 12.5 : 13.5
  return `<div class="mc-cluster" style="width:${size}px;height:${size}px;"><svg viewBox="0 0 40 40" width="${size}" height="${size}"><circle cx="20" cy="20" r="16" fill="#0b111a" fill-opacity="0.95"/>${arcs.join('')}<text x="20" y="20" text-anchor="middle" dominant-baseline="central" fill="#f1f5f9" font-size="${fontSize}" font-weight="700" font-family="ui-monospace, SFMono-Regular, Menlo, monospace">${total}</text></svg></div>`
}

function clusterTooltip(items: DiscoveredNode[]) {
  const counts: Record<string, number> = {}
  for (const n of items) counts[n.node_type_name] = (counts[n.node_type_name] || 0) + 1
  const parts = Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .map(([t, c]) => `${c} ${(NODE_META[t] || NODE_META.unknown).label}${c > 1 ? 's' : ''}`)
  return `${items.length} nodes (${parts.join(', ')}) — click to zoom`
}

function resolveHopNode(hopHex: string, nodes: DiscoveredNode[]) {
  const h = hopHex.toLowerCase()
  const matches = nodes.filter((n) => n.has_location && n.public_key.startsWith(h))
  return matches.find((m) => m.node_type === 2 || m.node_type === 3) || matches[0] || null
}

interface TraceHopResult {
  hash: string | null
  name: string
  snr: number | null
  is_self: boolean
  lat: number | null
  lon: number | null
}

interface TraceResult {
  ok: boolean
  path_sent: string
  rtt_ms?: number
  hops: TraceHopResult[]
  error?: string
}

function snrToneCls(snr: number | null | undefined) {
  if (snr == null) return 'text-slate-400 bg-slate-800/70'
  if (snr >= 2) return 'text-emerald-300 bg-emerald-500/15 ring-1 ring-emerald-500/35'
  if (snr >= -5) return 'text-amber-300 bg-amber-500/15 ring-1 ring-amber-500/35'
  return 'text-rose-300 bg-rose-500/15 ring-1 ring-rose-500/35'
}

interface DiagRecord {
  action: string
  ok: boolean
  metrics: { label: string; value: string }[]
  error?: string
}

function parseDiagMetrics(action: string, res: Record<string, unknown>): DiagRecord {
  const inner = (res.status || res.telemetry || res.result || res) as Record<string, unknown>
  const metrics: { label: string; value: string }[] = []
  const push = (label: string, val: unknown, fmt?: (v: number) => string) => {
    if (val === undefined || val === null || val === '') return
    if (typeof val === 'number' && fmt) metrics.push({ label, value: fmt(val) })
    else if (typeof val === 'object') metrics.push({ label, value: JSON.stringify(val) })
    else metrics.push({ label, value: String(val) })
  }
  const fmtUptime = (sec: number) => {
    const d = Math.floor(sec / 86400)
    const h = Math.floor((sec % 86400) / 3600)
    const m = Math.floor((sec % 3600) / 60)
    return d > 0 ? `${d}d ${h}h` : h > 0 ? `${h}h ${m}m` : `${m}m`
  }

  if (typeof inner === 'object' && inner !== null) {
    push('Battery', inner.bat, (v) => (v > 100 ? `${(v / 1000).toFixed(2)} V` : `${v}%`))
    push('Uptime', inner.uptime, fmtUptime)
    push('Noise Floor', inner.noise_floor, (v) => `${v} dBm`)
    push('Last SNR', inner.last_snr, (v) => `${v > 0 ? '+' : ''}${v.toFixed(1)} dB`)
    push('Last RSSI', inner.last_rssi, (v) => `${v} dBm`)
    push('RX / TX Pkts', inner.nb_recv != null ? `${inner.nb_recv} / ${inner.nb_sent ?? 0}` : null)
    push('Airtime', inner.airtime, (v) => `${v}s`)
    push('TX Queue', inner.tx_queue_len)
    if (metrics.length === 0) {
      for (const [k, v] of Object.entries(inner)) {
        if (k === 'ok' || k === 'pubkey_prefix' || v === null || v === undefined) continue
        push(k.replace(/_/g, ' '), v)
      }
    }
  }
  return { action, ok: true, metrics: metrics.slice(0, 10) }
}

function formatRoute(n: DiscoveredNode) {
  if (n.out_path_len === 0) return 'Direct (0 hops)'
  if (n.out_path_len > 0) {
    const step = (n.out_path_hash_mode + 1) * 2
    const hops: string[] = []
    for (let i = 0; i + step <= n.out_path.length; i += step) hops.push(n.out_path.slice(i, i + step))
    return `${n.out_path_len} hop${n.out_path_len === 1 ? '' : 's'}${hops.length ? ` (${hops.join(' → ')})` : ''}`
  }
  return 'Flood / Unknown'
}

export function MapView() {
  const {
    mapState,
    latestRfPacket,
    refreshMap,
    openDmThread,
    setRegisterPrefill,
    openSettings,
    toast,
  } = useGateway()

  const mapElRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const tileRef = useRef<L.LayerGroup | null>(null)
  const markersRef = useRef<L.LayerGroup | null>(null)
  const pathsRef = useRef<L.LayerGroup | null>(null)
  const fxRef = useRef<L.LayerGroup | null>(null)
  const autoFittedRef = useRef(false)

  const [enabledTypes, setEnabledTypes] = useState<Set<string>>(
    () => new Set(['gateway', 'chat', 'repeater', 'room_server', 'sensor', 'unknown'])
  )
  const [contactsOnly, setContactsOnly] = useState(false)
  const [allowedOnly, setAllowedOnly] = useState(false)
  const [freshness, setFreshness] = useState<'all' | '1h' | '24h' | '7d'>('all')
  const [search, setSearch] = useState('')
  const [showPaths, setShowPaths] = useState(true)
  const [showFx, setShowFx] = useState(true)
  const [clusterNodes, setClusterNodes] = useState(true)
  const [mapZoom, setMapZoom] = useState(4)
  const [baseLayer, setBaseLayer] = useState<string>('dark')
  const [sideTab, setSideTab] = useState<'nodes' | 'inspect' | 'traffic'>('nodes')
  const [mobilePanel, setMobilePanel] = useState<'map' | 'panel'>('map')
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const [diagOut, setDiagOut] = useState<Record<string, DiagRecord>>({})
  const [diagBusy, setDiagBusy] = useState<string | null>(null)
  const [traceHashBytes, setTraceHashBytes] = useState<1 | 2>(1)
  const [traceInput, setTraceInput] = useState('')
  const [traceBusy, setTraceBusy] = useState(false)
  const [traceResult, setTraceResult] = useState<TraceResult | null>(null)

  const allNodes = mapState?.nodes ?? []
  const selfNode = mapState?.self_node ?? null
  const rf = mapState?.rf_traffic
  const recentPackets = mapState?.recent_packets ?? []

  const filteredNodes = useMemo(() => {
    const q = search.trim().toLowerCase()
    const maxSec = freshness === '1h' ? 3600 : freshness === '24h' ? 86400 : freshness === '7d' ? 604800 : Infinity
    return allNodes.filter((n) => {
      if (!enabledTypes.has(n.node_type_name)) return false
      if (contactsOnly && !n.is_contact) return false
      if (allowedOnly && !n.is_allowed_client) return false
      if (maxSec < Infinity && formatTimeAgo(n.last_seen_at).seconds > maxSec) return false
      if (q && !`${n.name} ${n.public_key}`.toLowerCase().includes(q)) return false
      return true
    })
  }, [allNodes, enabledTypes, contactsOnly, allowedOnly, freshness, search])

  const selectedNode = useMemo(
    () => allNodes.find((n) => n.public_key === selectedKey) ?? null,
    [allNodes, selectedKey]
  )

  // Keep trace path input synced to the selected node's prefix (1-byte or 2-byte)
  useEffect(() => {
    if (selectedNode) {
      setTraceInput(selectedNode.public_key.slice(0, traceHashBytes * 2))
    }
  }, [selectedNode, traceHashBytes])

  const typeCounts = useMemo(() => {
    const c: Record<string, number> = {
      gateway: selfNode?.has_location ? 1 : 0,
      chat: 0,
      repeater: 0,
      room_server: 0,
      sensor: 0,
      unknown: 0,
    }
    for (const n of allNodes) c[n.node_type_name] = (c[n.node_type_name] || 0) + 1
    return c
  }, [allNodes, selfNode])

  // Init Leaflet map once
  useEffect(() => {
    if (!mapElRef.current || mapRef.current) return
    const m = L.map(mapElRef.current, {
      center: [39.8283, -98.5795],
      zoom: 4,
      zoomControl: true,
      preferCanvas: true,
    })
    pathsRef.current = L.layerGroup().addTo(m)
    markersRef.current = L.layerGroup().addTo(m)
    fxRef.current = L.layerGroup().addTo(m)
    mapRef.current = m
    setMapZoom(m.getZoom())
    m.on('zoomend', () => setMapZoom(m.getZoom()))
    void refreshMap()

    const ro = new ResizeObserver(() => m.invalidateSize())
    ro.observe(mapElRef.current)
    return () => {
      ro.disconnect()
      m.remove()
      mapRef.current = null
    }
  }, [refreshMap])

  // Switch tile layers cleanly
  useEffect(() => {
    const m = mapRef.current
    if (!m) return
    const spec = BASE_LAYERS[baseLayer] || BASE_LAYERS.dark
    if (tileRef.current) m.removeLayer(tileRef.current)
    tileRef.current = L.layerGroup(
      spec.urls.map((u) => L.tileLayer(u.url, { attribution: spec.attr, maxZoom: u.maxZoom }))
    ).addTo(m)
  }, [baseLayer])

  // Render zoom-aware clustered markers & route polylines reactively
  useEffect(() => {
    const m = mapRef.current
    if (!m || !markersRef.current || !pathsRef.current) return
    markersRef.current.clearLayers()
    pathsRef.current.clearLayers()

    const geoNodes = filteredNodes.filter((n) => n.has_location && n.lat != null && n.lon != null)
    const allPts: [number, number][] = []
    if (selfNode && selfNode.has_location && selfNode.lat != null && selfNode.lon != null && enabledTypes.has('gateway')) {
      allPts.push([selfNode.lat, selfNode.lon])
    }
    for (const n of geoNodes) allPts.push([n.lat!, n.lon!])

    // Auto-fit once before computing screen-space clusters at the resulting zoom
    if (!autoFittedRef.current && allPts.length) {
      autoFittedRef.current = true
      if (allPts.length === 1) m.setView(allPts[0], 13)
      else m.fitBounds(L.latLngBounds(allPts), { padding: [50, 50], maxZoom: 15 })
    }

    const z = Math.round(m.getZoom())
    // Scale icon size down as you zoom out so individual markers stay crisp
    const nodeSize = z >= 13 ? 30 : z >= 11 ? 25 : z >= 9 ? 21 : 17
    const gwSize = Math.min(34, nodeSize + 4)

    if (selfNode && selfNode.has_location && selfNode.lat != null && selfNode.lon != null && enabledTypes.has('gateway')) {
      const icon = L.divIcon({
        className: 'mc-divicon',
        html: markerHtml('gateway', true, 'fresh', false, gwSize),
        iconSize: [gwSize, gwSize],
        iconAnchor: [gwSize / 2, gwSize / 2],
      })
      L.marker([selfNode.lat, selfNode.lon], { icon, zIndexOffset: 600 })
        .bindTooltip(`${selfNode.name} (Local Gateway)`, { direction: 'top', offset: [0, -gwSize / 2] })
        .addTo(markersRef.current)
    }

    // Screen-space clustering when zoomed out (radius in pixels)
    const shouldCluster = clusterNodes && z < 15
    const clusterRadius = z <= 7 ? 42 : z <= 10 ? 36 : z <= 12 ? 30 : 24
    const clusterRadiusSq = clusterRadius * clusterRadius

    interface Cluster {
      items: DiscoveredNode[]
      sumLat: number
      sumLon: number
      px: number
      py: number
    }

    const clusters: Cluster[] = []
    const unclustered: DiscoveredNode[] = []

    for (const n of geoNodes) {
      // Keep the currently selected node unclustered so it stays focused
      if (!shouldCluster || n.public_key === selectedKey) {
        unclustered.push(n)
        continue
      }
      const p = m.project([n.lat!, n.lon!], z)
      let joined = false
      for (const cl of clusters) {
        const dx = p.x - cl.px
        const dy = p.y - cl.py
        if (dx * dx + dy * dy <= clusterRadiusSq) {
          cl.items.push(n)
          cl.sumLat += n.lat!
          cl.sumLon += n.lon!
          const len = cl.items.length
          cl.px = (cl.px * (len - 1) + p.x) / len
          cl.py = (cl.py * (len - 1) + p.y) / len
          joined = true
          break
        }
      }
      if (!joined) {
        clusters.push({ items: [n], sumLat: n.lat!, sumLon: n.lon!, px: p.x, py: p.y })
      }
    }

    // Single-node clusters become normal markers; multi-node clusters become count rings
    const singles: DiscoveredNode[] = [...unclustered]
    for (const cl of clusters) {
      if (cl.items.length === 1) {
        singles.push(cl.items[0])
      } else {
        const count = cl.items.length
        const clSize = count >= 50 ? 40 : count >= 10 ? 36 : 32
        const centerLat = cl.sumLat / count
        const centerLon = cl.sumLon / count
        const icon = L.divIcon({
          className: 'mc-divicon',
          html: clusterHtml(cl.items, clSize),
          iconSize: [clSize, clSize],
          iconAnchor: [clSize / 2, clSize / 2],
        })
        const mk = L.marker([centerLat, centerLon], { icon, zIndexOffset: 200 })
          .bindTooltip(clusterTooltip(cl.items), { direction: 'top', offset: [0, -clSize / 2] })
          .addTo(markersRef.current)
        mk.on('click', () => {
          const bounds = L.latLngBounds(cl.items.map((it) => [it.lat!, it.lon!] as [number, number]))
          if (bounds.getNorthEast().equals(bounds.getSouthWest())) {
            m.flyTo([centerLat, centerLon], Math.max(m.getZoom() + 2, 15), { duration: 0.45 })
          } else {
            m.fitBounds(bounds, { padding: [64, 64], maxZoom: 15 })
          }
        })
      }
    }

    // Gently fan out exact co-located nodes at high zoom so every node stays individually clickable
    const coordGroups = new Map<string, DiscoveredNode[]>()
    for (const n of singles) {
      const key = `${n.lat!.toFixed(5)},${n.lon!.toFixed(5)}`
      const arr = coordGroups.get(key)
      if (arr) arr.push(n)
      else coordGroups.set(key, [n])
    }

    for (const n of singles) {
      const groupKey = `${n.lat!.toFixed(5)},${n.lon!.toFixed(5)}`
      const group = coordGroups.get(groupKey) || [n]
      let renderLat = n.lat!
      let renderLon = n.lon!
      if (group.length > 1) {
        const idx = group.indexOf(n)
        const angle = (2 * Math.PI * idx) / group.length
        const spreadPx = Math.min(22, 12 + group.length * 2)
        const p = m.project([renderLat, renderLon], z)
        const unp = m.unproject(L.point(p.x + Math.cos(angle) * spreadPx, p.y + Math.sin(angle) * spreadPx), z)
        renderLat = unp.lat
        renderLon = unp.lng
      }

      const fr = formatTimeAgo(n.last_seen_at)
      const isSelected = n.public_key === selectedKey
      const icon = L.divIcon({
        className: 'mc-divicon',
        html: markerHtml(n.node_type_name, n.is_contact, fr.cls, isSelected, isSelected ? Math.max(nodeSize, 28) : nodeSize),
        iconSize: [isSelected ? Math.max(nodeSize, 28) : nodeSize, isSelected ? Math.max(nodeSize, 28) : nodeSize],
        iconAnchor: [(isSelected ? Math.max(nodeSize, 28) : nodeSize) / 2, (isSelected ? Math.max(nodeSize, 28) : nodeSize) / 2],
      })
      const mk = L.marker([renderLat, renderLon], { icon, zIndexOffset: isSelected ? 550 : 100 })
        .bindTooltip(`${n.name} (${(NODE_META[n.node_type_name] || NODE_META.unknown).label})`, {
          direction: 'top',
          offset: [0, -nodeSize / 2],
        })
        .addTo(markersRef.current)
      mk.on('click', () => {
        setSelectedKey(n.public_key)
        setSideTab('inspect')
        setTraceResult(null)
      })

      // Draw route polylines for unclustered nodes (highlighted if selected)
      if (showPaths && selfNode?.has_location && selfNode.lat != null && selfNode.lon != null && n.out_path_len >= 0) {
        const linePts: [number, number][] = [[renderLat, renderLon]]
        if (n.out_path_len > 0 && n.out_path) {
          const step = (n.out_path_hash_mode + 1) * 2
          for (let i = 0; i + step <= n.out_path.length; i += step) {
            const hop = resolveHopNode(n.out_path.slice(i, i + step), allNodes)
            if (hop && hop.lat != null && hop.lon != null && hop.public_key !== n.public_key) {
              linePts.push([hop.lat, hop.lon])
            }
          }
        }
        linePts.push([selfNode.lat, selfNode.lon])
        L.polyline(linePts, {
          color: isSelected ? '#facc15' : n.out_path_len === 0 ? '#22d3ee' : '#f59e0b',
          weight: isSelected ? 2.4 : 1.3,
          opacity: isSelected ? 0.85 : 0.32,
          dashArray: n.out_path_len === 0 ? undefined : '5 6',
        }).addTo(pathsRef.current)
      }
    }
  }, [filteredNodes, selfNode, enabledTypes, showPaths, selectedKey, allNodes, mapZoom, clusterNodes])

  // Animate live RF packets on the map
  useEffect(() => {
    if (!latestRfPacket || !showFx || !fxRef.current || !mapRef.current) return
    const pkt: RfPacket = latestRfPacket
    const isFlood = pkt.route_type.includes('FLOOD')
    const color = pkt.payload_type === 'ADVERT' ? '#22c55e' : isFlood ? '#f59e0b' : '#38bdf8'

    const pts: [number, number][] = []
    const origin = pkt.origin_key ? allNodes.find((n) => n.public_key === pkt.origin_key && n.has_location) : null
    if (origin && origin.lat != null && origin.lon != null) pts.push([origin.lat, origin.lon])
    for (const h of pkt.hops) {
      const hop = resolveHopNode(h, allNodes)
      if (hop && hop.lat != null && hop.lon != null && (!origin || hop.public_key !== origin.public_key)) {
        pts.push([hop.lat, hop.lon])
      }
    }
    if (selfNode?.has_location && selfNode.lat != null && selfNode.lon != null) {
      pts.push([selfNode.lat, selfNode.lon])
    }

    const layers: L.Layer[] = []
    if (pts.length) {
      const pulse = L.divIcon({
        className: 'mc-pulse-wrap',
        html: `<div class="mc-pulse-ring" style="border-color:${color};"></div>`,
        iconSize: [48, 48],
        iconAnchor: [24, 24],
      })
      layers.push(L.marker(pts[0], { icon: pulse, interactive: false }).addTo(fxRef.current))
    }
    if (pts.length >= 2) {
      layers.push(
        L.polyline(pts, { color, weight: 3, opacity: 0.9, className: 'mc-live-arc' }).addTo(fxRef.current)
      )
    }
    if (!layers.length) return
    const timer = window.setTimeout(() => {
      layers.forEach((l) => fxRef.current?.removeLayer(l))
    }, 5500)
    return () => window.clearTimeout(timer)
  }, [latestRfPacket, showFx, allNodes, selfNode])

  function fitNodes() {
    const m = mapRef.current
    if (!m) return
    const pts: [number, number][] = []
    if (selfNode?.has_location && selfNode.lat != null && selfNode.lon != null) pts.push([selfNode.lat, selfNode.lon])
    filteredNodes.forEach((n) => {
      if (n.has_location && n.lat != null && n.lon != null) pts.push([n.lat, n.lon])
    })
    if (!pts.length) return toast('No nodes with GPS coordinates to fit', 'info')
    if (pts.length === 1) m.setView(pts[0], 13)
    else m.fitBounds(L.latLngBounds(pts), { padding: [50, 50], maxZoom: 15 })
  }

  function focusNode(n: DiscoveredNode) {
    setSelectedKey(n.public_key)
    setSideTab('inspect')
    setMobilePanel('map')
    if (n.has_location && n.lat != null && n.lon != null && mapRef.current) {
      mapRef.current.flyTo([n.lat, n.lon], Math.max(mapRef.current.getZoom(), 13), { duration: 0.6 })
    }
  }

  async function runTrace(pathStr: string) {
    const clean = pathStr
      .split(',')
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean)
      .join(',')
    if (!clean) {
      toast('Enter at least one repeater hex prefix (e.g. 64 or 64,b4)', 'err')
      return
    }
    setTraceBusy(true)
    setTraceResult(null)
    try {
      const res = await api<TraceResult>('/api/radio/trace', {
        method: 'POST',
        body: JSON.stringify({ path: clean }),
      })
      setTraceResult(res)
      toast(`Echo returned in ${res.rtt_ms ?? '—'} ms`)

      // Animate the echo loop on the map for 8 seconds
      if (fxRef.current && mapRef.current) {
        const pts: [number, number][] = []
        if (selfNode?.has_location && selfNode.lat != null && selfNode.lon != null) {
          pts.push([selfNode.lat, selfNode.lon])
        }
        for (const h of res.hops) {
          if (!h.is_self && h.lat != null && h.lon != null) {
            pts.push([h.lat, h.lon])
          }
        }
        if (selfNode?.has_location && selfNode.lat != null && selfNode.lon != null && pts.length >= 2) {
          pts.push([selfNode.lat, selfNode.lon])
        }
        const layers: L.Layer[] = []
        if (pts.length >= 2) {
          layers.push(
            L.polyline(pts, { color: '#22d3ee', weight: 3.2, opacity: 0.95, className: 'mc-live-arc' }).addTo(
              fxRef.current
            )
          )
          const pulse = L.divIcon({
            className: 'mc-pulse-wrap',
            html: `<div class="mc-pulse-ring" style="border-color:#22d3ee;"></div>`,
            iconSize: [48, 48],
            iconAnchor: [24, 24],
          })
          layers.push(L.marker(pts[1], { icon: pulse, interactive: false }).addTo(fxRef.current))
          window.setTimeout(() => {
            layers.forEach((l) => fxRef.current?.removeLayer(l))
          }, 8000)
        }
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Trace failed'
      setTraceResult({ ok: false, path_sent: clean, hops: [], error: msg })
      toast(msg, 'err')
    } finally {
      setTraceBusy(false)
    }
  }

  async function runDiag(key: string, action: 'status' | 'telemetry' | 'discover' | 'reset') {
    setDiagBusy(action)
    const mapUrl = {
      status: `/api/radio/contacts/${encodeURIComponent(key)}/status`,
      telemetry: `/api/radio/contacts/${encodeURIComponent(key)}/telemetry`,
      discover: `/api/radio/contacts/${encodeURIComponent(key)}/discover-path`,
      reset: `/api/radio/contacts/${encodeURIComponent(key)}/reset-path`,
    }[action]
    try {
      const res = await api<Record<string, unknown>>(mapUrl, { method: 'POST' })
      setDiagOut((prev) => ({ ...prev, [key]: parseDiagMetrics(action, res) }))
      toast(`${action} complete`)
      if (action === 'discover' || action === 'reset') await refreshMap()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Diagnostic failed'
      setDiagOut((prev) => ({ ...prev, [key]: { action, ok: false, metrics: [], error: msg } }))
      toast(msg, 'err')
    } finally {
      setDiagBusy(null)
    }
  }

  const toggleType = (t: string) => {
    setEnabledTypes((prev) => {
      const next = new Set(prev)
      if (next.has(t)) next.delete(t)
      else next.add(t)
      return next
    })
  }

  const hasActiveFilters =
    enabledTypes.size < Object.keys(NODE_META).length || contactsOnly || allowedOnly || freshness !== 'all'

  const rfColor =
    rf?.activity_level === 'high'
      ? 'text-rose-400'
      : rf?.activity_level === 'moderate'
        ? 'text-amber-400'
        : rf?.activity_level === 'quiet'
          ? 'text-emerald-400'
          : 'text-slate-400'

  return (
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
      {/* Full-Bleed Map Canvas */}
      <div className={`${mobilePanel === 'map' ? 'flex' : 'hidden lg:flex'} relative min-h-0 min-w-0 flex-1`}>
        <div ref={mapElRef} className="h-full w-full" />

        {/* Compact Top-Left Live RF Pill (taps open RF feed) */}
        <button
          type="button"
          onClick={() => {
            setSideTab('traffic')
            setMobilePanel('panel')
          }}
          title="Live RF Traffic — click to open packet feed"
          className="pointer-events-auto absolute top-3 left-14 z-[450] inline-flex items-center gap-2 rounded-full border border-slate-700/80 bg-[#090d14]/88 px-3 py-1.5 font-mono text-xs text-slate-200 shadow-lg backdrop-blur-md transition-colors hover:border-slate-600 cursor-pointer"
        >
          <Activity className={`h-3.5 w-3.5 ${rfColor}`} />
          <span className="font-semibold text-white">{rf?.packets_1m ?? 0}/m</span>
          {rf?.last_snr != null && (
            <span className="border-l border-slate-700 pl-2 text-[11px] text-slate-400">
              {rf.last_snr > 0 ? '+' : ''}
              {rf.last_snr.toFixed(1)}dB
            </span>
          )}
          <span className="hidden border-l border-slate-700 pl-2 text-[11px] text-slate-400 sm:inline">
            {filteredNodes.length} nodes
          </span>
        </button>

        {/* Minimal Floating Icon Rail (Top-Right) */}
        <div className="pointer-events-auto absolute top-3 right-3 z-[450] flex flex-col gap-2">
          <button
            type="button"
            onClick={() => setFiltersOpen((v) => !v)}
            title="Filters & Map Layers"
            aria-label="Filters & Map Layers"
            className={`relative grid h-10 w-10 place-items-center rounded-xl border shadow-lg backdrop-blur-md transition-colors cursor-pointer ${
              filtersOpen
                ? 'border-sky-500 bg-sky-600/90 text-white'
                : 'border-slate-700/80 bg-[#090d14]/88 text-slate-200 hover:bg-slate-800/90'
            }`}
          >
            <SlidersHorizontal className="h-4 w-4" />
            {hasActiveFilters && !filtersOpen && (
              <span className="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-sky-400" />
            )}
          </button>

          <button
            type="button"
            onClick={fitNodes}
            title="Fit Nodes"
            aria-label="Fit Nodes"
            className="grid h-10 w-10 place-items-center rounded-xl border border-slate-700/80 bg-[#090d14]/88 text-slate-200 shadow-lg backdrop-blur-md transition-colors hover:bg-slate-800/90 cursor-pointer"
          >
            <Crosshair className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={async () => {
              try {
                await api('/api/map/sync', { method: 'POST' })
                toast('Synced radio contacts')
                await refreshMap()
              } catch (err) {
                toast(err instanceof Error ? err.message : 'Sync failed', 'err')
              }
            }}
            title="Sync Radio Contacts"
            aria-label="Sync Radio Contacts"
            className="grid h-10 w-10 place-items-center rounded-xl border border-slate-700/80 bg-[#090d14]/88 text-slate-200 shadow-lg backdrop-blur-md transition-colors hover:bg-slate-800/90 cursor-pointer"
          >
            <RefreshCw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => setMobilePanel('panel')}
            title="Nodes & RF Drawer"
            aria-label="Nodes & RF Drawer"
            className="relative grid h-10 w-10 place-items-center rounded-xl border border-slate-700/80 bg-[#090d14]/88 text-slate-200 shadow-lg backdrop-blur-md transition-colors hover:bg-slate-800/90 lg:hidden cursor-pointer"
          >
            <List className="h-4 w-4" />
            <span className="absolute -bottom-1 -right-1 rounded-full bg-sky-600 px-1.5 font-mono text-[9px] font-bold text-white">
              {filteredNodes.length}
            </span>
          </button>
        </div>

        {/* Floating Filters & Layers Sheet (on demand only) */}
        {filtersOpen && (
          <>
            <div className="fixed inset-0 z-[455]" onClick={() => setFiltersOpen(false)} />
            <div className="mc-pop-in pointer-events-auto absolute top-3 right-15 z-[460] w-72 max-w-[calc(100vw-5rem)] max-h-[calc(100%-1.5rem)] overflow-y-auto rounded-2xl border border-slate-700/80 bg-[#0d131d]/95 p-3.5 shadow-2xl backdrop-blur-md space-y-3.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-white">Map &amp; Filters</span>
                <button
                  type="button"
                  onClick={() => setFiltersOpen(false)}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>

              {/* Base Layer Picker */}
              <div className="grid grid-cols-4 gap-1 rounded-xl bg-[#090d14] p-1 text-[11px]">
                {Object.entries(BASE_LAYERS).map(([k, v]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setBaseLayer(k)}
                    className={`rounded-lg py-1.5 font-medium transition-colors cursor-pointer ${
                      baseLayer === k ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {v.label.split(' ')[0]}
                  </button>
                ))}
              </div>

              {/* Display Toggles */}
              <div className="flex items-center justify-between rounded-xl bg-[#090d14] px-3 py-2 text-xs">
                <Switch checked={clusterNodes} onChange={setClusterNodes} label="Cluster" />
                <Switch checked={showPaths} onChange={setShowPaths} label="Paths" />
                <Switch checked={showFx} onChange={setShowFx} label="FX" />
              </div>

              {/* Node Type Chips */}
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(NODE_META).map(([key, meta]) => {
                  const on = enabledTypes.has(key)
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => toggleType(key)}
                      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium transition-all cursor-pointer ${
                        on
                          ? 'bg-slate-800 text-slate-100 ring-1 ring-slate-600'
                          : 'bg-[#090d14] text-slate-500 ring-1 ring-slate-800 opacity-60'
                      }`}
                    >
                      <span className="h-2 w-2 rounded-full" style={{ backgroundColor: meta.color }} />
                      <span>{meta.label.split(' ')[0]}</span>
                      <span className="font-mono text-[10px] text-slate-400">{typeCounts[key] ?? 0}</span>
                    </button>
                  )
                })}
              </div>

              {/* Scope & Freshness */}
              <div className="space-y-2 border-t border-slate-800 pt-2.5 text-xs">
                <div className="flex items-center justify-between">
                  <Switch checked={contactsOnly} onChange={setContactsOnly} label="Contacts only" />
                  <Switch checked={allowedOnly} onChange={setAllowedOnly} label="Allowed" />
                </div>
                <div className="grid grid-cols-4 gap-1 rounded-xl bg-[#090d14] p-1 text-[11px]">
                  {(
                    [
                      ['all', 'All'],
                      ['1h', '1h'],
                      ['24h', '24h'],
                      ['7d', '7d'],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setFreshness(val)}
                      className={`rounded-lg py-1 font-medium cursor-pointer ${
                        freshness === val ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              {/* Footer Maintenance */}
              <div className="flex items-center justify-between border-t border-slate-800 pt-2.5 text-[11px]">
                <span className="font-mono text-slate-500">
                  RX {rf?.total_rx ?? 0} · FL {rf?.flood_rx ?? 0}
                </span>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const res = await api<{ deleted: number }>('/api/map/prune', { method: 'POST' })
                      toast(`Pruned ${res.deleted} stale node(s)`)
                      await refreshMap()
                    } catch (err) {
                      toast(err instanceof Error ? err.message : 'Prune failed', 'err')
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-slate-400 hover:bg-slate-800 hover:text-rose-300 cursor-pointer"
                >
                  <Trash2 className="h-3 w-3" /> Prune stale
                </button>
              </div>
            </div>
          </>
        )}

        {/* Mobile Bottom Peek Card (keeps map visible when tapping a marker!) */}
        {selectedNode && mobilePanel === 'map' && (
          <div className="mc-sheet-up pointer-events-auto absolute inset-x-3 bottom-3 z-[450] rounded-2xl border border-slate-700/85 bg-[#0d131d]/95 p-3.5 shadow-2xl backdrop-blur-md lg:hidden">
            {(() => {
              const meta = NODE_META[selectedNode.node_type_name] || NODE_META.unknown
              const isInfra = selectedNode.node_type === 2 || selectedNode.node_type === 3
              const dist =
                selfNode?.has_location &&
                selfNode.lat != null &&
                selfNode.lon != null &&
                selectedNode.has_location &&
                selectedNode.lat != null &&
                selectedNode.lon != null
                  ? formatDistanceBearing(selfNode.lat, selfNode.lon, selectedNode.lat, selectedNode.lon)
                  : null
              return (
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: meta.color }} />
                        <span className="truncate text-sm font-semibold text-white">{selectedNode.name}</span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
                        <span>{meta.label}</span>
                        {dist && <span className="text-sky-300">{dist.label}</span>}
                        {selectedNode.last_snr != null && (
                          <span>
                            {selectedNode.last_snr > 0 ? '+' : ''}
                            {selectedNode.last_snr.toFixed(1)}dB
                          </span>
                        )}
                        <span>{formatTimeAgo(selectedNode.last_seen_at).label}</span>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedKey(null)}
                      aria-label="Close"
                      className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  {traceResult && (
                    <div
                      className={`rounded-xl border px-2.5 py-1.5 font-mono text-[11px] ${
                        traceResult.ok
                          ? 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200'
                          : 'border-rose-500/35 bg-rose-500/10 text-rose-200'
                      }`}
                    >
                      {traceResult.ok ? (
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span>Echo OK · {traceResult.rtt_ms ?? '—'}ms</span>
                          <div className="flex items-center gap-1.5">
                            {traceResult.hops.map((h, i) => (
                              <span key={i} className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${snrToneCls(h.snr)}`}>
                                {h.is_self ? '↩' : '→'} {h.snr != null ? `${h.snr > 0 ? '+' : ''}${h.snr.toFixed(1)}dB` : '—'}
                              </span>
                            ))}
                          </div>
                        </div>
                      ) : (
                        <span>{traceResult.error || 'No echo received'}</span>
                      )}
                    </div>
                  )}

                  <div className="flex items-center gap-2">
                    {isInfra ? (
                      <Button
                        variant="primary"
                        size="sm"
                        className="flex-1"
                        disabled={traceBusy}
                        onClick={() => runTrace(selectedNode.public_key.slice(0, traceHashBytes * 2))}
                      >
                        {traceBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Radar className="h-3.5 w-3.5" />}
                        {traceBusy ? 'Tracing…' : 'Silent Echo'}
                      </Button>
                    ) : (
                      <Button
                        variant="primary"
                        size="sm"
                        className="flex-1"
                        onClick={() => openDmThread(selectedNode.public_key)}
                      >
                        <MessageSquare className="h-3.5 w-3.5" /> Message
                      </Button>
                    )}
                    {!isInfra && !selectedNode.client_id && (
                      <Button
                        size="sm"
                        onClick={() => {
                          setRegisterPrefill({
                            name: selectedNode.name,
                            public_key: selectedNode.public_key,
                            notes: 'Added from Map',
                          })
                          openSettings('clients')
                        }}
                      >
                        <UserPlus className="h-3.5 w-3.5" /> Allow
                      </Button>
                    )}
                    <Button
                      size="sm"
                      onClick={() => {
                        setSideTab('inspect')
                        setMobilePanel('panel')
                      }}
                    >
                      <ChevronUp className="h-3.5 w-3.5" /> Details
                    </Button>
                  </div>
                </div>
              )
            })()}
          </div>
        )}
      </div>

      {/* Right Drawer (Smooth slide-up sheet on mobile, clean fixed rail on desktop) */}
      <aside
        key={mobilePanel === 'panel' ? 'drawer-open' : 'drawer-closed'}
        className={`${
          mobilePanel === 'panel' ? 'mc-sheet-up flex' : 'hidden lg:flex'
        } min-h-0 w-full flex-1 flex-col bg-[#0d131d] lg:w-88 lg:flex-none lg:animate-none lg:border-l lg:border-slate-800`}
      >
        <div className="flex items-center border-b border-slate-800 text-xs font-semibold">
          <div className="grid flex-1 grid-cols-3">
            {(
              [
                ['nodes', `Nodes (${filteredNodes.length})`],
                ['inspect', 'Inspector'],
                ['traffic', `RF (${recentPackets.length})`],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setSideTab(id)}
                className={`border-b-2 py-2.5 transition-colors cursor-pointer ${
                  sideTab === id
                    ? 'border-sky-400 bg-sky-500/8 text-sky-300'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => setMobilePanel('map')}
            aria-label="Back to Map"
            className="mr-2 grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

          {sideTab === 'nodes' && (
            <div className="flex min-h-0 flex-1 flex-col">
              <div className="border-b border-slate-800 p-2.5">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-slate-500" />
                  <input
                    className={`${inputCls} pl-9`}
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Filter by name or key..."
                  />
                </div>
              </div>
              <div className="flex-1 divide-y divide-slate-800/70 overflow-y-auto">
                {filteredNodes.map((n) => {
                  const meta = NODE_META[n.node_type_name] || NODE_META.unknown
                  const fr = formatTimeAgo(n.last_seen_at)
                  const dist =
                    selfNode?.has_location &&
                    selfNode.lat != null &&
                    selfNode.lon != null &&
                    n.has_location &&
                    n.lat != null &&
                    n.lon != null
                      ? formatDistanceBearing(selfNode.lat, selfNode.lon, n.lat, n.lon)
                      : null
                  return (
                    <button
                      key={n.public_key}
                      type="button"
                      onClick={() => focusNode(n)}
                      className={`flex w-full flex-col gap-1 px-3.5 py-2.5 text-left transition-colors cursor-pointer hover:bg-slate-800/40 ${
                        selectedKey === n.public_key ? 'bg-sky-500/10' : ''
                      }`}
                    >
                      <div className="flex items-center gap-2">
                        <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: meta.color }} />
                        <span className="truncate text-xs font-semibold text-slate-100">{n.name}</span>
                        {n.is_contact && <Badge tone="warn">contact</Badge>}
                        <span className="ml-auto shrink-0 font-mono text-[10px] text-slate-500">{fr.label}</span>
                      </div>
                      <div className="flex items-center gap-1.5 font-mono text-[11px] text-slate-400">
                        <span>{meta.label.split(' ')[0]}</span>
                        {dist ? (
                          <>
                            <span>·</span>
                            <span className="text-sky-300/90">{dist.label}</span>
                          </>
                        ) : (
                          <span>· no GPS</span>
                        )}
                        {n.last_snr != null && (
                          <>
                            <span>·</span>
                            <span>
                              {n.last_snr > 0 ? '+' : ''}
                              {n.last_snr.toFixed(1)}dB
                            </span>
                          </>
                        )}
                      </div>
                    </button>
                  )
                })}
                {filteredNodes.length === 0 && (
                  <div className="p-6 text-center text-xs text-slate-500">
                    No nodes match your current filters. Connect your companion radio or click Sync Radio.
                  </div>
                )}
              </div>
            </div>
          )}

          {sideTab === 'inspect' && (
            <div className="flex-1 overflow-y-auto p-4">
              {selectedNode ? (
                (() => {
                  const isInfra = selectedNode.node_type === 2 || selectedNode.node_type === 3
                  const dist =
                    selfNode?.has_location &&
                    selfNode.lat != null &&
                    selfNode.lon != null &&
                    selectedNode.has_location &&
                    selectedNode.lat != null &&
                    selectedNode.lon != null
                      ? formatDistanceBearing(selfNode.lat, selfNode.lon, selectedNode.lat, selectedNode.lon)
                      : null
                  const diag = diagOut[selectedNode.public_key]
                  return (
                    <div className="space-y-4">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <h3 className="truncate text-base font-semibold text-white">{selectedNode.name}</h3>
                          <Badge tone="sky">
                            {(NODE_META[selectedNode.node_type_name] || NODE_META.unknown).label}
                          </Badge>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          {dist && <Badge tone="ok">{dist.label}</Badge>}
                          {selectedNode.is_allowed_client ? (
                            <Badge tone="ok">Allowed</Badge>
                          ) : selectedNode.is_radio_contact ? (
                            <Badge tone="warn">Contact</Badge>
                          ) : (
                            <Badge tone="neutral">Discovered</Badge>
                          )}
                          {selectedNode.client_roles.map((r) => (
                            <Badge key={r} tone="purple">{r}</Badge>
                          ))}
                        </div>
                      </div>

                      {/* Clean Icon Metric Grid */}
                      <div className="grid grid-cols-2 gap-2">
                        <div className="rounded-xl border border-slate-800 bg-[#090d14] p-2.5">
                          <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-500">
                            <Signal className="h-3 w-3 text-cyan-400" /> Signal
                          </div>
                          <div className="mt-1 font-mono text-xs font-semibold text-slate-200">
                            {selectedNode.last_snr != null
                              ? `${selectedNode.last_snr > 0 ? '+' : ''}${selectedNode.last_snr.toFixed(1)} dB`
                              : '—'}
                            {selectedNode.last_rssi != null ? ` · ${selectedNode.last_rssi}` : ''}
                          </div>
                        </div>
                        <div className="rounded-xl border border-slate-800 bg-[#090d14] p-2.5">
                          <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-500">
                            <Waypoints className="h-3 w-3 text-amber-400" /> Route
                          </div>
                          <div className="mt-1 truncate font-mono text-xs font-semibold text-slate-200">
                            {formatRoute(selectedNode)}
                          </div>
                        </div>
                        <div className="rounded-xl border border-slate-800 bg-[#090d14] p-2.5">
                          <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-500">
                            <MapPin className="h-3 w-3 text-sky-400" /> Position
                          </div>
                          <div className="mt-1 truncate font-mono text-[11px] text-slate-300">
                            {selectedNode.has_location && selectedNode.lat != null && selectedNode.lon != null
                              ? `${selectedNode.lat.toFixed(4)}, ${selectedNode.lon.toFixed(4)}`
                              : 'No GPS'}
                          </div>
                        </div>
                        <div className="rounded-xl border border-slate-800 bg-[#090d14] p-2.5">
                          <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-slate-500">
                            <Activity className="h-3 w-3 text-emerald-400" /> Seen
                          </div>
                          <div className="mt-1 font-mono text-xs text-slate-300">
                            {formatTimeAgo(selectedNode.last_seen_at).label}
                          </div>
                        </div>
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">
                        Key: <span className="text-slate-300">{formatKeyShort(selectedNode.public_key)}</span>
                      </div>

                      {/* Contextual Primary Actions based on Node Type */}
                      {!isInfra && (
                        <div className="grid grid-cols-2 gap-2">
                          <Button variant="primary" size="sm" onClick={() => openDmThread(selectedNode.public_key)}>
                            <MessageSquare className="h-3.5 w-3.5" /> Open DM
                          </Button>
                          {!selectedNode.client_id ? (
                            <Button
                              size="sm"
                              onClick={() => {
                                setRegisterPrefill({
                                  name: selectedNode.name,
                                  public_key: selectedNode.public_key,
                                  notes: 'Registered from Mesh Map',
                                })
                                openSettings('clients')
                              }}
                            >
                              <UserPlus className="h-3.5 w-3.5" /> Allow Client
                            </Button>
                          ) : (
                            <Button size="sm" disabled={diagBusy !== null} onClick={() => runDiag(selectedNode.public_key, 'discover')}>
                              <Waypoints className="h-3.5 w-3.5" /> Discover
                            </Button>
                          )}
                        </div>
                      )}

                      {/* Silent Trace / Echo (primary for Repeaters & Room Servers) */}
                      {isInfra && (
                        <div className="space-y-2.5 border-t border-slate-800 pt-3">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                              Silent Trace / Echo
                            </span>
                            <div className="inline-flex rounded-lg border border-slate-700 bg-[#090d14] p-0.5 text-[10px] font-mono">
                              {([1, 2] as const).map((b) => (
                                <button
                                  key={b}
                                  type="button"
                                  onClick={() => setTraceHashBytes(b)}
                                  className={`rounded px-1.5 py-0.5 cursor-pointer ${
                                    traceHashBytes === b ? 'bg-sky-600 text-white' : 'text-slate-400 hover:text-slate-200'
                                  }`}
                                >
                                  {b}B
                                </button>
                              ))}
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            <input
                              className={`${inputCls} font-mono`}
                              value={traceInput}
                              onChange={(e) => setTraceInput(e.target.value)}
                              placeholder="e.g. 64 or 64,b4"
                            />
                            <Button
                              size="md"
                              variant="primary"
                              disabled={traceBusy || diagBusy !== null}
                              onClick={() => runTrace(traceInput)}
                              className="shrink-0"
                            >
                              {traceBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Radar className="h-4 w-4" />}
                              {traceBusy ? 'Tracing…' : 'Echo'}
                            </Button>
                          </div>

                          {traceResult && (
                            <div
                              className={`rounded-xl border p-2.5 text-xs ${
                                traceResult.ok
                                  ? 'border-cyan-500/35 bg-cyan-500/8'
                                  : 'border-rose-500/35 bg-rose-500/10 text-rose-200'
                              }`}
                            >
                              {traceResult.ok ? (
                                <div className="space-y-1.5">
                                  <div className="flex items-center justify-between text-[11px]">
                                    <span className="font-semibold text-cyan-300">Echo OK ({traceResult.path_sent})</span>
                                    {traceResult.rtt_ms != null && (
                                      <span className="font-mono text-slate-400">RTT {traceResult.rtt_ms} ms</span>
                                    )}
                                  </div>
                                  <div className="space-y-1 font-mono text-[11px]">
                                    {traceResult.hops.map((h, idx) => (
                                      <div
                                        key={`${h.hash || 'self'}-${idx}`}
                                        className="flex items-center justify-between gap-2 rounded-lg bg-[#090d14]/80 px-2 py-1"
                                      >
                                        <div className="flex min-w-0 items-center gap-1.5">
                                          <span className="text-slate-500">{h.is_self ? '↩' : '→'}</span>
                                          <span className={`truncate ${h.is_self ? 'text-sky-300' : 'text-slate-200'}`}>
                                            {h.is_self ? `${h.name} (return)` : h.name}
                                          </span>
                                          {h.hash && <span className="text-[10px] text-slate-500">[{h.hash}]</span>}
                                        </div>
                                        <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${snrToneCls(h.snr)}`}>
                                          {h.snr != null ? `${h.snr > 0 ? '+' : ''}${h.snr.toFixed(1)} dB` : '—'}
                                        </span>
                                      </div>
                                    ))}
                                  </div>
                                </div>
                              ) : (
                                <div className="text-xs">{traceResult.error || 'No echo received'}</div>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Node Diagnostics */}
                      <div className="space-y-2 border-t border-slate-800 pt-3">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          Diagnostics
                        </div>
                        <div className="grid grid-cols-2 gap-2">
                          {isInfra && (
                            <>
                              <Button size="sm" disabled={diagBusy !== null || traceBusy} onClick={() => runDiag(selectedNode.public_key, 'status')}>
                                <Radio className="h-3.5 w-3.5" /> Status
                              </Button>
                              <Button size="sm" disabled={diagBusy !== null || traceBusy} onClick={() => runDiag(selectedNode.public_key, 'telemetry')}>
                                <SlidersHorizontal className="h-3.5 w-3.5" /> Telemetry
                              </Button>
                            </>
                          )}
                          <Button size="sm" disabled={diagBusy !== null || traceBusy} onClick={() => runDiag(selectedNode.public_key, 'discover')}>
                            <Waypoints className="h-3.5 w-3.5" /> Discover
                          </Button>
                          <Button size="sm" disabled={diagBusy !== null || traceBusy} onClick={() => runDiag(selectedNode.public_key, 'reset')}>
                            <RotateCcw className="h-3.5 w-3.5" /> Reset Path
                          </Button>
                        </div>

                        {diag && (
                          <div
                            className={`rounded-xl border p-2.5 ${
                              diag.ok
                                ? 'border-slate-800 bg-[#090d14]'
                                : 'border-rose-500/35 bg-rose-500/10 text-xs text-rose-200'
                            }`}
                          >
                            {diag.ok ? (
                              <div className="grid grid-cols-2 gap-2">
                                {diag.metrics.map((m, idx) => (
                                  <div key={idx} className="rounded-lg bg-slate-900/70 px-2.5 py-1.5">
                                    <div className="text-[10px] capitalize text-slate-500">{m.label}</div>
                                    <div className="truncate font-mono text-xs font-semibold text-slate-200">{m.value}</div>
                                  </div>
                                ))}
                                {diag.metrics.length === 0 && (
                                  <div className="col-span-2 text-xs text-emerald-300">OK ({diag.action})</div>
                                )}
                              </div>
                            ) : (
                              <div>{diag.error}</div>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  )
                })()
              ) : (
                <div className="space-y-4 py-4">
                  <div className="flex flex-col items-center justify-center gap-2 py-4 text-center text-xs text-slate-500">
                    <Compass className="h-8 w-8 text-slate-700" />
                    Tap any node on the map to inspect it, or run a silent Trace / Echo on any repeater hash below.
                  </div>
                  <div className="space-y-2 rounded-2xl border border-slate-800 bg-[#090d14] p-3">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                      Quick Silent Trace / Echo
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        className={`${inputCls} font-mono`}
                        value={traceInput}
                        onChange={(e) => setTraceInput(e.target.value)}
                        placeholder="e.g. 3a or 64,b4"
                      />
                      <Button
                        size="md"
                        variant="primary"
                        disabled={traceBusy}
                        onClick={() => runTrace(traceInput)}
                        className="shrink-0"
                      >
                        {traceBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Radar className="h-4 w-4" />}
                        Echo
                      </Button>
                    </div>
                    {traceResult && (
                      <div
                        className={`rounded-lg border p-2 text-xs ${
                          traceResult.ok
                            ? 'border-cyan-500/35 bg-cyan-500/8'
                            : 'border-rose-500/35 bg-rose-500/10 text-rose-200'
                        }`}
                      >
                        {traceResult.ok ? (
                          <div className="space-y-1 font-mono text-[11px]">
                            <div className="flex justify-between text-cyan-300">
                              <span>Echo OK ({traceResult.path_sent})</span>
                              {traceResult.rtt_ms != null && <span>{traceResult.rtt_ms} ms</span>}
                            </div>
                            {traceResult.hops.map((h, idx) => (
                              <div key={idx} className="flex items-center justify-between gap-2">
                                <span className="truncate text-slate-300">
                                  {h.is_self ? `↩ ${h.name}` : `→ ${h.name}`}
                                </span>
                                <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${snrToneCls(h.snr)}`}>
                                  {h.snr != null ? `${h.snr > 0 ? '+' : ''}${h.snr.toFixed(1)} dB` : '—'}
                                </span>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div>{traceResult.error || 'No echo received'}</div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {sideTab === 'traffic' && (
            <div className="flex-1 divide-y divide-slate-800/70 overflow-y-auto">
              {recentPackets.map((p) => {
                const lastHopHex = p.hops.length ? p.hops[p.hops.length - 1] : null
                const lastHopNode = lastHopHex ? resolveHopNode(lastHopHex, allNodes) : null
                return (
                  <div
                    key={p.id}
                    onClick={() => {
                      const target =
                        (p.origin_key && allNodes.find((n) => n.public_key === p.origin_key)) || lastHopNode
                      if (target) focusNode(target)
                    }}
                    className="cursor-pointer space-y-1 px-3.5 py-2.5 hover:bg-slate-800/40"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-xs font-semibold text-white">{p.payload_type}</span>
                      <Badge tone={p.route_type.includes('FLOOD') ? 'warn' : 'ok'}>
                        {p.route_type.includes('FLOOD') ? 'FLOOD' : 'DIRECT'}
                      </Badge>
                      <span className="ml-auto font-mono text-[10px] text-slate-500">
                        {formatLocalTime(p.timestamp)}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2 text-xs text-slate-300">
                      <span className="truncate">
                        {p.origin_name ||
                          p.channel_name ||
                          (lastHopNode ? `via ${lastHopNode.name}` : lastHopHex ? `via ${lastHopHex}` : 'RF Packet')}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] text-slate-400">{p.path_len}h</span>
                    </div>
                    <div className="flex items-center justify-between font-mono text-[10px] text-slate-500">
                      <span className={p.snr != null && p.snr >= 2 ? 'text-emerald-400' : 'text-slate-400'}>
                        {p.snr != null ? `${p.snr > 0 ? '+' : ''}${p.snr.toFixed(1)}dB` : '—'}
                        {p.rssi != null ? ` · ${p.rssi}dBm` : ''}
                      </span>
                      <span>{p.payload_length}B</span>
                    </div>
                  </div>
                )
              })}
              {recentPackets.length === 0 && (
                <div className="p-6 text-center text-xs text-slate-500">Listening for live RF packets…</div>
              )}
            </div>
          )}
        </aside>
    </div>
  )
}
