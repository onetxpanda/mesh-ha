import React, { useEffect, useState } from 'react'
import { X } from 'lucide-react'

export function Badge({
  children,
  tone = 'neutral',
  className = '',
}: {
  children: React.ReactNode
  tone?: 'neutral' | 'sky' | 'ok' | 'warn' | 'err' | 'purple'
  className?: string
}) {
  const styles: Record<string, string> = {
    neutral: 'bg-slate-800/90 text-slate-300 border-slate-700/80',
    sky: 'bg-sky-500/15 text-sky-300 border-sky-500/35',
    ok: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35',
    warn: 'bg-amber-500/15 text-amber-300 border-amber-500/35',
    err: 'bg-rose-500/15 text-rose-300 border-rose-500/35',
    purple: 'bg-purple-500/15 text-purple-300 border-purple-500/35',
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium leading-tight ${styles[tone]} ${className}`}
    >
      {children}
    </span>
  )
}

export function StatusBadge({ status }: { status: string }) {
  const toneMap: Record<string, 'ok' | 'warn' | 'err' | 'neutral'> = {
    ok: 'ok',
    sent: 'ok',
    denied_role: 'warn',
    unknown_command: 'warn',
    cooldown: 'warn',
    pending_confirm: 'warn',
    invalid_args: 'warn',
    invalid_confirmation: 'warn',
    denied_unknown: 'err',
    denied_disabled: 'err',
    traffic_policy: 'err',
    error: 'err',
    channel_rx: 'neutral',
    ignored: 'neutral',
  }
  return <Badge tone={toneMap[status] ?? 'neutral'}>{status}</Badge>
}

export function Switch({
  checked,
  onChange,
  disabled = false,
  label,
}: {
  checked: boolean
  onChange: (val: boolean) => void
  disabled?: boolean
  label?: string
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="inline-flex items-center gap-2.5 text-left disabled:opacity-50"
    >
      <span
        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full border transition-colors ${
          checked
            ? 'border-sky-400/60 bg-sky-500/85'
            : 'border-slate-700 bg-slate-800'
        }`}
      >
        <span
          className={`inline-block h-4.5 w-4.5 transform rounded-full bg-white shadow transition-transform ${
            checked ? 'translate-x-5.5' : 'translate-x-0.5'
          }`}
        />
      </span>
      {label && <span className="text-sm text-slate-200">{label}</span>}
    </button>
  )
}

export function Button({
  children,
  variant = 'secondary',
  size = 'md',
  className = '',
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'danger' | 'ghost'
  size?: 'xs' | 'sm' | 'md'
}) {
  const variants = {
    primary: 'bg-sky-600 hover:bg-sky-500 text-white border-sky-500/70 shadow-sm shadow-sky-950/50',
    secondary: 'bg-slate-800/90 hover:bg-slate-700/90 text-slate-100 border-slate-700',
    danger: 'bg-rose-500/15 hover:bg-rose-500/25 text-rose-300 border-rose-500/40',
    ghost: 'bg-transparent hover:bg-slate-800/70 text-slate-300 border-transparent',
  }
  const sizes = {
    xs: 'h-8 px-2.5 text-xs rounded-lg',
    sm: 'h-9 px-3 text-xs rounded-xl',
    md: 'h-10 px-4 text-sm rounded-xl',
  }
  return (
    <button
      {...props}
      className={`inline-flex items-center justify-center gap-1.5 border font-medium transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${variants[variant]} ${sizes[size]} ${className}`}
    >
      {children}
    </button>
  )
}

/** Two-click inline confirmation button (never uses window.confirm) */
export function ConfirmButton({
  label,
  confirmLabel = 'Confirm?',
  onConfirm,
  size = 'xs',
  className = '',
}: {
  label: React.ReactNode
  confirmLabel?: string
  onConfirm: () => void | Promise<void>
  size?: 'xs' | 'sm' | 'md'
  className?: string
}) {
  const [armed, setArmed] = useState(false)
  useEffect(() => {
    if (!armed) return
    const t = window.setTimeout(() => setArmed(false), 3500)
    return () => window.clearTimeout(t)
  }, [armed])

  return (
    <Button
      type="button"
      size={size}
      variant="danger"
      className={className}
      onClick={(e) => {
        e.stopPropagation()
        if (!armed) {
          setArmed(true)
          return
        }
        setArmed(false)
        void onConfirm()
      }}
    >
      {armed ? confirmLabel : label}
    </Button>
  )
}

export function Modal({
  open,
  title,
  subtitle,
  onClose,
  wide = false,
  children,
}: {
  open: boolean
  title: string
  subtitle?: string
  onClose: () => void
  wide?: boolean
  children: React.ReactNode
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null
  return (
    <div
      className="mc-backdrop-in fixed inset-0 z-50 flex items-end justify-center bg-black/70 p-0 backdrop-blur-xs sm:items-center sm:p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className={`mc-sheet-up flex max-h-[88vh] w-full flex-col overflow-hidden rounded-t-2xl border border-slate-700/80 bg-[#111824] pb-[env(safe-area-inset-bottom)] shadow-2xl sm:rounded-2xl sm:pb-0 ${
          wide ? 'sm:max-w-3xl' : 'sm:max-w-xl'
        }`}
      >
        <div className="flex items-start justify-between gap-4 border-b border-slate-800 px-4 py-3.5 sm:px-5 sm:py-4">
          <div>
            <h2 className="text-base font-semibold text-white">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-slate-400">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="overflow-y-auto p-4 sm:p-5">{children}</div>
      </div>
    </div>
  )
}

export function Card({
  children,
  className = '',
}: {
  children: React.ReactNode
  className?: string
}) {
  return (
    <div className={`rounded-2xl border border-slate-800/90 bg-[#101722] ${className}`}>
      {children}
    </div>
  )
}

const inputBase =
  'rounded-xl border border-slate-700/80 bg-[#090d14] text-left text-slate-100 placeholder-slate-500 transition-colors focus:border-sky-500 focus:outline-none focus:ring-1 focus:ring-sky-500/40'

export const inputCls = `${inputBase} h-10 w-full px-3 text-sm leading-normal`
export const textareaCls = `${inputBase} w-full px-3 py-2 text-sm leading-relaxed`
export const numInputCls = `${inputBase} h-9 w-24 shrink-0 px-3 font-mono text-sm leading-normal`
export const pairInputCls = `${inputBase} h-9 w-16 shrink-0 px-2.5 font-mono text-sm leading-normal`
export const selectRowCls = `${inputBase} h-9 w-40 shrink-0 px-3 text-sm leading-normal`

export const labelCls = 'block text-xs font-medium text-slate-400 mb-1.5'
