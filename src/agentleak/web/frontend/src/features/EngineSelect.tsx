// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { useMeta } from "@/lib/meta"

export function EngineSelect({ id, value, onChange, prefetch, onPrefetch }: {
  prefetch: boolean
  onPrefetch: (enabled: boolean) => void
  id: string
  value: string
  onChange: (engine: string) => void
}) {
  const meta = useMeta()
  const engines = meta?.detection_engines ?? [{ id: "agentleak", label: "AgentLeak", configured: true }]
  const alternatives = engines.some((e) => e.configured && e.id !== "agentleak")
  const current = engines.find((e) => e.id === value)
  return (
    <div className="space-y-1.5">
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger id={id} aria-describedby={id + "-note"}>
          <SelectValue placeholder={value} />
        </SelectTrigger>
        <SelectContent className="max-h-[min(22rem,var(--radix-select-content-available-height))] max-w-[calc(100vw-2rem)]">
          {engines.map((e) => (
            <SelectItem key={e.id} value={e.id} disabled={!e.configured}>
              {e.label}{e.id === "agentleak" ? " (default)" : !e.configured ? " · Not configured" : ""}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <p id={id + "-note"} className="text-xs text-muted-foreground">
        {meta && !current?.configured
          ? "This engine is unavailable. Select another engine to resume analysis."
          : value === "agentleak"
            ? alternatives ? "Uses local patterns and dictionaries. You can change this in project settings."
              : "Uses local patterns and dictionaries. Other engines require setup on this server."
            : "Runs on this server. Other enabled detectors and custom rules still apply."}
      </p>
      {value !== "agentleak" && meta?.engine_prefetch && (
        <label className="flex items-center gap-2 pt-1 text-xs">
          <Switch checked={prefetch} onCheckedChange={onPrefetch} aria-label="Preload on save" />
          Preload on save when the server has capacity
        </label>
      )}
    </div>
  )
}
