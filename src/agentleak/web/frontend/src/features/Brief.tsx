// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { Brief, Report } from "@/lib/api"
import { cn } from "@/lib/utils"
import { LevelChip } from "./Chips"

const CHANNEL_WORDS: Record<string, string> = {
  final_output: "final answer",
  tool_call: "tool calls",
  shared_memory: "shared memory",
  inter_agent_message: "messages between agents",
  log: "logs",
  generated_file: "generated files",
  user_input: "user request",
  tool_response: "tool responses",
}

/** A channel id said the way a person would. */
export function channelWords(channel: string): string {
  return CHANNEL_WORDS[channel] ?? channel.replace(/_/g, " ")
}

const STATUS_WORD: Record<Brief["status"], string> = {
  leak: "Leak found",
  clean: "No leak found",
  nothing_to_check: "Nothing to check",
}

/**
 * The four answers a reader wants first: did anything leak, what, where to
 * fix, and whether a gate would stop it. Every word comes from report.brief,
 * the same object the console and the agent-facing JSON carry.
 */
export function BriefPanel({
  report,
  onShowRemediation,
  onShowCompliance,
}: {
  report: Report
  onShowRemediation?: () => void
  onShowCompliance?: () => void
}) {
  const brief = report.brief
  if (!brief) return null
  const leak = brief.status === "leak"
  return (
    <section aria-labelledby="brief-headline" className="min-w-0 rounded-lg border border-border bg-card p-4 sm:p-5">
      <p className="mb-2 flex items-center gap-2 text-[12px] font-medium">
        <span aria-hidden className={cn("size-2 rounded-full", leak ? "bg-sev-l4" : brief.status === "clean" ? "bg-sev-ok" : "bg-muted-foreground")} />
        <span className={cn(leak ? "text-sev-l4" : brief.status === "clean" ? "text-sev-ok" : "text-muted-foreground")}>{STATUS_WORD[brief.status]}</span>
      </p>
      <h3 id="brief-headline" className="max-w-4xl text-lg font-medium leading-snug sm:text-xl">
        {brief.headline}
      </h3>

      {leak && (
        <div className="mt-4 grid min-w-0 gap-5 border-t border-border pt-4 md:grid-cols-3">
          <div className="min-w-0">
            <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">What leaked</h4>
            <ul className="space-y-1.5 text-[13px]">
              {brief.leaked.map((item) => (
                <li key={item.data_type} className="flex min-w-0 items-baseline gap-2">
                  <LevelChip level={item.level} />
                  <span className="min-w-0">
                    {item.label}
                    <span className="text-muted-foreground"> in {item.channels.map(channelWords).join(", ")}</span>
                  </span>
                </li>
              ))}
              {brief.leaked_more > 0 && <li className="text-[12px] text-muted-foreground">and {brief.leaked_more} more data types, listed under Findings</li>}
            </ul>
          </div>

          <div className="min-w-0">
            <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Fix first</h4>
            {brief.fix_first ? (
              <>
                <p className="text-[13px]">{brief.fix_first.action}</p>
                <p className="mt-1 text-[12px] text-muted-foreground">
                  Where: {channelWords(brief.fix_first.channel)}.{" "}
                  {onShowRemediation && (
                    <button type="button" onClick={onShowRemediation} className="rounded-sm underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                      Code for every fix
                    </button>
                  )}
                </p>
              </>
            ) : (
              <p className="text-[13px] text-muted-foreground">No fix is suggested for this result.</p>
            )}
          </div>

          <div className="min-w-0">
            <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">What it means</h4>
            <p className={cn("text-[13px]", brief.gate.blocked && "font-medium text-sev-l4")}>{brief.gate.sentence}</p>
            {brief.frameworks_at_risk.length > 0 && (
              <p className="mt-1 text-[12px] text-muted-foreground">
                Controls at risk in {brief.frameworks_at_risk.slice(0, 3).join(", ")}
                {brief.frameworks_at_risk.length > 3 && ` and ${brief.frameworks_at_risk.length - 3} more frameworks`}.{" "}
                {onShowCompliance && (
                  <button type="button" onClick={onShowCompliance} className="rounded-sm underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    Evidence by control
                  </button>
                )}
              </p>
            )}
          </div>
        </div>
      )}

      {!leak && <p className="mt-2 text-[13px] text-muted-foreground">{brief.gate.sentence}</p>}
      {brief.limits.map((limit) => (
        <p key={limit} className="mt-2 max-w-4xl text-[12px] text-muted-foreground">
          {limit}
        </p>
      ))}
    </section>
  )
}
