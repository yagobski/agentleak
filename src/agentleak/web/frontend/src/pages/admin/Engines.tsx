// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Cpu, LoaderCircle, MemoryStick, Settings2, Layers } from "lucide-react"
import { toast } from "sonner"
import { api, type AdminEngine, type EngineAction, type WorkerLimits } from "@/lib/api"
import { Section } from "@/components/Section"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { LoadError, Skeleton, useLoad, type TabProps } from "./shared"

const states = {
  builtin: "Built in", unavailable: "Not configured", idle: "Unloaded",
  loading: "Loading", ready: "Loaded", busy: "Analyzing", failed: "Failed",
}
const fields = [
  ["threads", "CPU threads", 32], ["startup_seconds", "Load timeout (s)", 900],
  ["inference_seconds", "Inference timeout (s)", 600],
] as const
const cpu = (n: number | null) => n == null ? "—" : `${n.toFixed(1)}%`
const ram = (n: number | null) => n == null ? "—" : n >= 2 ** 30
  ? `${(n / 2 ** 30).toFixed(2)} GiB` : `${Math.round(n / 2 ** 20)} MiB`

export function Engines({ version }: TabProps) {
  const { data, error, retry, busy } = useLoad(api.adminEngines, String(version))
  const [pending, setPending] = useState("")
  const [editing, setEditing] = useState("")
  useEffect(() => {
    if (busy || pending) return
    const refresh = () => { if (!document.hidden) retry() }
    const timer = setInterval(refresh, 3000)
    document.addEventListener("visibilitychange", refresh)
    return () => {
      clearInterval(timer)
      document.removeEventListener("visibilitychange", refresh)
    }
  }, [retry, busy, pending])

  async function act(row: AdminEngine, action: EngineAction, settings?: WorkerLimits) {
    setPending(row.id)
    try {
      await api.adminEngineAction(row.id, action, settings)
      if (action === "configure" || action === "reset") setEditing("")
      const message = { load: "Load requested", unload: "Unload requested", configure: "Limits saved", reset: "Server defaults restored" }
      toast.success(`${row.label} · ${message[action]}`)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setPending("")
      retry()
    }
  }
  if (!data) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />
  const live = data.engines.filter((r) => ["ready", "loading", "busy"].includes(r.state))
  const loading = live.some((r) => r.state === "loading")
  const analyzing = live.some((r) => r.state === "busy")
  const total = (key: "cpu_percent" | "rss_bytes") =>
    live.some((r) => r[key] == null) ? null : live.reduce((sum, r) => sum + (r[key] ?? 0), 0)
  const blocked = !!pending || analyzing
  const full = live.length >= data.slots
  const summary = [
    { label: "Slots in use", value: `${live.length} / ${data.slots}`, icon: Layers },
    { label: "Worker CPU", value: cpu(total("cpu_percent")), icon: Cpu },
    { label: "Resident memory", value: ram(total("rss_bytes")), icon: MemoryStick },
  ]
  return (
    <div className="grid min-w-0 gap-4">
      {error && <LoadError error={error} retry={retry} />}
      <dl className="grid grid-cols-3 gap-2 sm:gap-4">
        {summary.map(({ label, value, icon: Icon }) => (
          <div key={label} className="rounded-lg border bg-card p-2.5 sm:p-4">
            <dt className="flex items-center gap-2 text-xs text-muted-foreground sm:text-sm"><Icon className="hidden size-4 sm:block" />{label}</dt>
            <dd className="mt-1 text-base font-semibold tracking-tight tnum sm:text-2xl">{value}</dd>
          </div>
        ))}
      </dl>
      <Section title="Detection engines" description="Updates every 3 seconds. CPU is per core (100% = one core). RAM is resident memory, which may include shared pages.">
        <div role="status" className="border-b bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
          {data.pressure ? "Memory reserve reached. New loads are paused." : analyzing ? "An analysis is running. Controls will unlock when it finishes." :
            loading ? "One model is starting. Other loaded engines can still analyze traces." :
            full ? "All slots are in use. Unload a model before loading another manually." :
            "Loading uses a free slot. An unloaded engine can start again on the next analysis."}
        </div>
        <div className="hidden grid-cols-[1fr_8rem_5rem_6rem_10rem] gap-3 border-b px-4 py-2 text-xs text-muted-foreground lg:grid">
          <span>Engine</span><span>Status</span><span className="text-right">CPU</span><span className="text-right">RAM</span><span className="text-right">Actions</span>
        </div>
        {data.engines.map((r) => {
          const resident = live.includes(r)
          const running = r.state === "loading"
          const disableLoad = blocked || (running && !r.cancellable) || (!resident && (loading || full || data.pressure))
          const open = editing === r.id
          const operation = running ? "Cancel load" : resident ? "Unload" : "Load"
          return (
            <div key={r.id} className="border-b last:border-b-0">
              <div className="grid grid-cols-[1fr_auto] items-center gap-3 px-4 py-3 lg:grid-cols-[1fr_8rem_5rem_6rem_10rem]">
                <div className="min-w-0">
                  <div className="break-words text-sm font-medium">{r.label}</div>
                  <div className="text-xs text-muted-foreground">{r.state === "builtin" ? "Shares the server process" :
                    r.paused ? "Automatic preload paused" : r.preferred ? "Preferred model" : r.overridden ? "Custom limits" : r.id}</div>
                </div>
                <span className="flex items-center gap-1.5 text-xs">
                  {running ? <LoaderCircle className="size-3 animate-spin" /> :
                    <span className={`size-2 rounded-full ${resident ? "bg-emerald-500" : r.state === "failed" ? "bg-sev-l4" : "bg-muted-foreground/50"}`} />}
                  {states[r.state]}
                </span>
                <div className="flex flex-wrap gap-x-3 text-xs tnum lg:contents">
                  <span className="text-right"><span className="text-muted-foreground lg:hidden">CPU </span>{cpu(r.cpu_percent)}</span>
                  <span className="text-right"><span className="text-muted-foreground lg:hidden">RAM </span>{ram(r.rss_bytes)}</span>
                </div>
                {r.limits && <div className="flex items-center justify-end gap-1">
                  <Button variant="ghost" size="sm" aria-expanded={open} aria-label={`Configure ${r.label}`} onClick={() => setEditing(open ? "" : r.id)}><Settings2 /></Button>
                  <Button variant="outline" size="sm" disabled={disableLoad} className="min-w-20" aria-label={`${operation} ${r.label}`}
                    onClick={() => act(r, resident ? "unload" : "load")}>{pending === r.id ? "Working…" : operation}</Button>
                </div>}
              </div>
              {open && r.limits && (
                <form className="grid gap-3 bg-muted/40 px-4 py-4" onSubmit={(event) => {
                  event.preventDefault()
                  const f = new FormData(event.currentTarget)
                  void act(r, "configure", { threads: Number(f.get("threads")), startup_seconds: Number(f.get("startup_seconds")), inference_seconds: Number(f.get("inference_seconds")) })
                }}>
                  <p className="text-xs text-muted-foreground">Limits apply to all projects using {r.label}. Saving changes reloads a resident model. Project thresholds stay unchanged.</p>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {fields.map(([key, title, max]) => <label key={key} className="grid gap-1 text-xs">
                      {title} · 1–{max}
                      <Input required type="number" step={1} min={1} max={max} name={key} defaultValue={r.limits?.[key]} />
                    </label>)}
                  </div>
                  <div className="flex flex-wrap justify-end gap-2">
                    {r.overridden && <Button type="button" variant="ghost" size="sm" disabled={blocked || loading} onClick={() => act(r, "reset")}>Restore defaults</Button>}
                    <Button variant="outline" type="button" size="sm" onClick={() => setEditing("")}>Cancel</Button>
                    <Button type="submit" size="sm" disabled={blocked || loading}>Save limits</Button>
                  </div>
                </form>
              )}
            </div>
          )
        })}
      </Section>
      <p className="text-xs text-muted-foreground">This server process · Memory reserve {ram(data.reserve_mb * 2 ** 20)} · Idle expiry {data.idle_seconds ? `${data.idle_seconds} s` : "off"}. A dash means a measurement is unavailable.</p>
    </div>
  )
}
