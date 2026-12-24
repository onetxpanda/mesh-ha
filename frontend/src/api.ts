export class ApiError extends Error {
  status: number
  retryAfter?: number

  constructor(message: string, status: number, retryAfter?: number) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

/**
 * Resolve an API/SSE path relative to the current page base directory so it works
 * identically at `/` and under Home Assistant Ingress (`/api/hassio_ingress/<token>/`).
 */
export function resolveUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  const clean = path.replace(/^\/+/, '')
  const pathname = window.location.pathname
  const baseDir = pathname.endsWith('/') ? pathname : `${pathname}/`
  return `${baseDir}${clean}`
}

export async function api<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(resolveUrl(path), {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  })
  const text = await res.text()
  let data: unknown = null
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = { detail: text }
    }
  }
  if (!res.ok) {
    const obj = data as { detail?: unknown } | null
    const detail = obj?.detail
      ? typeof obj.detail === 'string'
        ? obj.detail
        : JSON.stringify(obj.detail)
      : res.statusText || `HTTP ${res.status}`
    const ra = res.headers.get('Retry-After')
    throw new ApiError(detail, res.status, ra ? Number(ra) : undefined)
  }
  return data as T
}

export function formatKeyShort(key: string | null | undefined): string {
  if (!key) return '—'
  if (key.length > 16) return `${key.slice(0, 12)}…${key.slice(-4)}`
  return key
}

export function formatTimeAgo(iso: string | null | undefined): { label: string; seconds: number; cls: 'fresh' | 'recent' | 'stale' } {
  if (!iso) return { label: 'never', seconds: Infinity, cls: 'stale' }
  const ms = Date.now() - Date.parse(iso)
  if (Number.isNaN(ms)) return { label: 'unknown', seconds: Infinity, cls: 'stale' }
  const sec = Math.max(0, Math.floor(ms / 1000))
  if (sec < 60) return { label: `${sec}s ago`, seconds: sec, cls: 'fresh' }
  if (sec < 3600) return { label: `${Math.floor(sec / 60)}m ago`, seconds: sec, cls: 'fresh' }
  if (sec < 86400) return { label: `${Math.floor(sec / 3600)}h ago`, seconds: sec, cls: 'recent' }
  return { label: `${Math.floor(sec / 86400)}d ago`, seconds: sec, cls: 'stale' }
}

export function formatLocalTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const now = new Date()
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  if (sameDay) {
    return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  }
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' }) +
    ' ' +
    d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
}

export function formatDistanceBearing(
  lat1: number,
  lon1: number,
  lat2: number,
  lon2: number
): { km: number; compass: string; label: string } {
  const R = 6371
  const p1 = (lat1 * Math.PI) / 180
  const p2 = (lat2 * Math.PI) / 180
  const dp = ((lat2 - lat1) * Math.PI) / 180
  const dl = ((lon2 - lon1) * Math.PI) / 180
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2
  const km = 2 * R * Math.asin(Math.sqrt(a))
  const y = Math.sin(dl) * Math.cos(p2)
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl)
  const deg = ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360
  const dirs = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW']
  const compass = dirs[Math.floor((deg + 22.5) / 45) % 8]
  const distStr = km < 1 ? `${Math.round(km * 1000)} m` : km < 10 ? `${km.toFixed(1)} km` : `${Math.round(km)} km`
  return { km, compass, label: `${distStr} ${compass}` }
}

export function utf8Bytes(str: string): number {
  return new TextEncoder().encode(str).length
}

/**
 * Reliable clipboard copy across desktop browsers and iOS Safari / standalone PWAs.
 * Always writes the exact string with no extra whitespace/newlines.
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  const clean = text.trim()
  if (!clean) return false
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(clean)
      return true
    } catch {
      // Fall through to execCommand fallback (common on iOS Safari PWA)
    }
  }
  try {
    const el = document.createElement('textarea')
    el.value = clean
    el.setAttribute('readonly', '')
    el.style.position = 'fixed'
    el.style.top = '0'
    el.style.left = '-9999px'
    el.style.opacity = '0'
    document.body.appendChild(el)
    el.focus()
    el.select()
    el.setSelectionRange(0, clean.length)
    const ok = document.execCommand('copy')
    document.body.removeChild(el)
    return ok
  } catch {
    return false
  }
}
