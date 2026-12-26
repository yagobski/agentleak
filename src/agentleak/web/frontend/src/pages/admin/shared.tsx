// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react"
import { Search } from "lucide-react"
import type { AdminUser, AuditLogEntry } from "@/lib/api"
import { cn } from "@/lib/utils"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { formatStamp } from "@/features/RunsTable"

/** What every tab is handed: a counter that moves on refresh, and a way to open an account. */
export interface TabProps {
  version: number
  openAccount: (uid: string) => void
}

/** Load once per key and again on refresh, keeping the last answer on screen meanwhile. */
export function useLoad<T>(load: () => Promise<T>, key: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(true)
  const [attempt, setAttempt] = useState(0)
  const latest = useRef(load)
  latest.current = load
  useEffect(() => {
    let live = true
    setBusy(true)
    latest
      .current()
      .then((d) => {
        if (!live) return
        setData(d)
        setError("")
      })
      .catch((e) => live && setError((e as Error).message))
      .finally(() => live && setBusy(false))
    return () => {
      live = false
    }
  }, [key, attempt])
  const retry = useCallback(() => setAttempt((n) => n + 1), [])
  return { data, error, busy, retry }
}

/** The error of a load, above whatever is still shown. */
export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  if (!error) return null
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-sev-l3/40 bg-card px-4 py-3 text-sm">
      <span className="min-w-0 break-words">Could not load this: {error}</span>
      <Button size="sm" variant="outline" onClick={retry}>
        Try again
      </Button>
    </div>
  )
}

export function Skeleton({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-3 rounded-lg border border-border bg-card p-4" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-7 rounded bg-muted motion-safe:animate-pulse" />
      ))}
    </div>
  )
}

export function Filter({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <div className="relative min-w-[160px] flex-1 max-sm:basis-full sm:max-w-[17rem]">
      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <Input value={value} onChange={(e) => onChange(e.target.value)} placeholder={label} aria-label={label} data-shortcut="search" maxLength={200} className="h-9 pl-8 text-[13px]" />
    </div>
  )
}

/** A short set of exclusive choices, each optionally with its count. */
export function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { id: T; label: string; count?: number }[]
  onChange: (v: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex max-w-full flex-wrap gap-1 rounded-md border border-border p-0.5">
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          aria-pressed={value === o.id}
          onClick={() => onChange(o.id)}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-[8px] px-2.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            value === o.id ? "bg-sidebar-accent text-primary" : "text-muted-foreground hover:bg-muted",
          )}
        >
          {o.label}
          {o.count !== undefined && <span className="text-xs tnum opacity-80">{o.count}</span>}
        </button>
      ))}
    </div>
  )
}

export const selectClass = "h-9 min-w-0 rounded-md border border-input bg-card px-2 text-[13px]"

export const num = (n: number | null | undefined): ReactNode => <span className="tnum">{n == null ? "–" : n.toLocaleString("en-US")}</span>

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`

/** "5 min ago", for a time that has passed. */
export function ago(epoch: number, now = Date.now() / 1000): string {
  const s = Math.max(0, now - epoch)
  if (s < 60) return "just now"
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  const days = Math.floor(s / 86400)
  if (days < 60) return days === 1 ? "yesterday" : `${days} days ago`
  return formatStamp(epoch).slice(0, 10)
}

export function When({ at, none = "never" }: { at: number | null | undefined; none?: string }) {
  if (!at) return <span className="text-muted-foreground">{none}</span>
  return (
    <time dateTime={new Date(at * 1000).toISOString()} title={formatStamp(at)} className="whitespace-nowrap text-[13px] text-muted-foreground">
      {ago(at)}
    </time>
  )
}

export function AccountState({ user }: { user: Pick<AdminUser, "disabled" | "is_admin"> }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      {user.is_admin && <Badge>Admin</Badge>}
      {user.disabled ? (
        <Badge variant="outline" className="border-sev-l4/40 text-sev-l4">Disabled</Badge>
      ) : (
        !user.is_admin && <Badge variant="muted">Member</Badge>
      )}
    </span>
  )
}

/** A link-like button that opens an account from any list. */
export function OwnerLink({ id, email, openAccount }: { id: string; email: string; openAccount: (uid: string) => void }) {
  if (!id || !email) return <span className="text-muted-foreground">no owner</span>
  return (
    <button
      type="button"
      title={email}
      onClick={(e) => {
        e.stopPropagation()
        openAccount(id)
      }}
      className="block max-w-full truncate rounded-sm sm:max-w-[15rem] text-left text-[13px] underline decoration-border underline-offset-2 hover:decoration-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {email}
    </button>
  )
}

const FLAGS: Record<string, string> = {
  "is_admin=True": "Made admin",
  "is_admin=False": "Admin role removed",
  "disabled=True": "Account disabled",
  "disabled=False": "Account enabled",
}

/** An audit entry in words. An action this page does not know keeps its own name. */
export function describeAction(e: Pick<AuditLogEntry, "action" | "detail">): { title: string; detail: string } {
  if (e.action.startsWith("engine.")) {
    const verbs: Record<string, string> = { load: "Load requested", unload: "Unload requested", configure: "Limits saved", reset: "Limits restored" }
    return { title: verbs[e.action.slice(7)] ?? e.action, detail: e.detail }
  }
  if (e.action === "user.update") {
    const parts = e.detail.split(", ").filter(Boolean)
    if (parts.length && parts.every((p) => FLAGS[p])) return { title: parts.map((p) => FLAGS[p]).join(", "), detail: "" }
    return { title: "Account changed", detail: e.detail }
  }
  if (e.action === "user.delete") return { title: "Account deleted", detail: e.detail }
  if (e.action === "user.sign_out") {
    const n = Number(/^sessions=(\d+)$/.exec(e.detail)?.[1] ?? NaN)
    return { title: "Signed out everywhere", detail: Number.isNaN(n) ? e.detail : `${plural(n, "session")} ended` }
  }
  if (e.action === "cloud.org.update") return { title: "Organization changed", detail: e.detail }
  return { title: e.action, detail: e.detail }
}

export function bytes(n: number | null | undefined): string {
  if (n == null) return "unknown"
  const units = ["B", "KB", "MB", "GB", "TB"]
  let i = 0
  let v = n
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${i && v < 10 ? v.toFixed(1) : Math.round(v)} ${units[i]}`
}
