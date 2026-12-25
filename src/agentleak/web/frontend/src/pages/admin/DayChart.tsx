// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useState, type KeyboardEvent } from "react"
import type { AdminDailyUsage } from "@/lib/api"

export type DayMetric = "runs" | "signups" | "api_calls" | "code_scans"

/** An even, round top for the axis, so its middle tick is a whole number. */
export function axisTop(max: number): number {
  if (max <= 2) return 2
  const power = 10 ** Math.floor(Math.log10(max))
  for (const step of [1, 2, 4, 6, 8, 10]) {
    const top = step * power
    if (top >= max && top % 2 === 0) return top
  }
  return 10 * power
}

const dayLabel = (date: string) =>
  new Date(`${date}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" })

const NAMES: Record<DayMetric, [string, string]> = {
  runs: ["run", "runs"],
  signups: ["sign-up", "sign-ups"],
  api_calls: ["agent API call", "agent API calls"],
  code_scans: ["code scan", "code scans"],
}

/**
 * One bar per UTC day. Runs split into passed and blocked. The arrow keys move
 * through the days when the chart has the focus; the table view has every value.
 */
export function DayChart({ days, metric }: { days: AdminDailyUsage[]; metric: DayMetric }) {
  const [at, setAt] = useState<number | null>(null)
  const top = axisTop(Math.max(0, ...days.map((d) => d[metric])))
  const total = days.reduce((sum, d) => sum + d[metric], 0)
  const names = NAMES[metric]
  const every = Math.max(1, Math.ceil(days.length / 7))
  const day = at === null ? null : days[at]

  function onKeyDown(e: KeyboardEvent) {
    const last = days.length - 1
    const next = { ArrowLeft: Math.max(0, (at ?? days.length) - 1), ArrowRight: Math.min(last, (at ?? -1) + 1), Home: 0, End: last }[e.key]
    if (e.key === "Escape") setAt(null)
    if (next === undefined) return
    e.preventDefault()
    setAt(next)
  }

  return (
    <div className="px-4 pb-3 pt-4">
      <div className="flex gap-2">
        <div aria-hidden className="flex h-44 w-8 shrink-0 flex-col justify-between text-right text-[11px] leading-none text-muted-foreground tnum">
          <span>{top.toLocaleString("en-US")}</span>
          <span>{(top / 2).toLocaleString("en-US")}</span>
          <span>0</span>
        </div>
        <div className="relative min-w-0 flex-1">
          <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 flex h-44 flex-col justify-between">
            <span className="border-t border-border/60" />
            <span className="border-t border-border/60" />
            <span className="border-t border-border" />
          </div>
          <div
            role="group"
            tabIndex={0}
            aria-label={`${total.toLocaleString("en-US")} ${total === 1 ? names[0] : names[1]} in ${days.length} days. Use the arrow keys to read each day.`}
            onKeyDown={onKeyDown}
            onBlur={() => setAt(null)}
            onMouseLeave={() => setAt(null)}
            className="relative flex h-44 rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {days.map((d, i) => {
              const value = d[metric]
              const blocked = metric === "runs" ? d.blocked_runs : 0
              return (
                <div
                  key={d.date}
                  onMouseEnter={() => setAt(i)}
                  onClick={() => setAt(i)}
                  className={`flex min-w-0 flex-1 items-end justify-center px-px ${at === i ? "bg-muted/70" : ""}`}
                >
                  {value > 0 && (
                    <div className="flex w-full max-w-6 flex-col gap-0.5" style={{ height: `${(value / top) * 100}%`, minHeight: 3 }}>
                      {blocked > 0 && <span className="min-h-0.5 rounded-t bg-sev-l4" style={{ flex: blocked }} />}
                      {value > blocked && (
                        <span className={`min-h-0.5 bg-primary dark:bg-primary/80 ${blocked ? "" : "rounded-t"}`} style={{ flex: value - blocked }} />
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
          <div aria-hidden className="mt-1.5 flex text-[11px] text-muted-foreground">
            {days.map((d, i) => (
              <span key={d.date} className="relative h-4 min-w-0 flex-1">
                {(days.length - 1 - i) % every === 0 && (
                  <span className={`absolute whitespace-nowrap ${i === days.length - 1 ? "right-0" : "left-1/2 -translate-x-1/2"}`}>{dayLabel(d.date)}</span>
                )}
              </span>
            ))}
          </div>
          {day && at !== null && (
            <div
              role="status"
              className="pointer-events-none absolute -top-2 z-10 whitespace-nowrap rounded-md border border-border bg-popover px-3 py-2 text-xs shadow-md"
              style={at < days.length / 2 ? { left: `calc(${((at + 1) / days.length) * 100}% + 6px)` } : { right: `calc(${(1 - at / days.length) * 100}% + 6px)` }}
            >
              <span className="block text-muted-foreground">{dayLabel(day.date)}</span>
              <span className="mt-0.5 block font-semibold tnum">
                {day[metric].toLocaleString("en-US")} {day[metric] === 1 ? names[0] : names[1]}
              </span>
              {metric === "runs" && day.runs > 0 && <span className="block tnum">{day.blocked_runs} blocked</span>}
            </div>
          )}
        </div>
      </div>
      {metric === "runs" && (
        <ul className="mt-2 flex gap-4 pl-10 text-xs text-muted-foreground">
          <li className="flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-sm bg-primary dark:bg-primary/80" />Passed</li>
          <li className="flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-sm bg-sev-l4" />Blocked</li>
        </ul>
      )}
    </div>
  )
}
