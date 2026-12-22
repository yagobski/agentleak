// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { Link } from "react-router-dom"
import { ArrowRight, Network, Play, Plug, Rows3, Settings, Swords, type LucideIcon } from "lucide-react"
import type { Project, RunSummary } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { VerdictLabel } from "@/features/Chips"
import { formatStamp } from "@/features/RunsTable"
import type { ProjectTab, ProjectTabId } from "@/lib/projectTabs"

const ICONS: Partial<Record<ProjectTabId, LucideIcon>> = {
  audit: Play,
  redteam: Swords,
  runs: Rows3,
  agents: Network,
  connect: Plug,
  settings: Settings,
}

/** The latest run in one sentence a non-specialist can act on. */
export function latestInWords(run: Pick<RunSummary, "leaked_secrets" | "blocked">): string {
  if (run.leaked_secrets === 0) return "The latest run leaked nothing on any channel."
  const values = run.leaked_secrets === 1 ? "1 sensitive value" : `${run.leaked_secrets} sensitive values`
  return run.blocked
    ? `The latest run leaked ${values}. The release gate would stop it.`
    : `The latest run leaked ${values}. The release gate lets it through.`
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 font-mono text-lg leading-none tnum">{value}</dd>
    </div>
  )
}

/** Where the project stands, then one card per thing the reader can do in it. */
export function ProjectOverview({
  project,
  runs,
  tabs,
  canWrite,
  onOpen,
}: {
  project: Project
  runs: RunSummary[]
  tabs: ProjectTab[]
  canWrite: boolean
  onOpen: (tab: ProjectTabId) => void
}) {
  const latest = [...runs].sort((a, b) => b.created_at - a.created_at)[0] ?? project.last_run ?? null
  const others = tabs.filter((t) => t.id !== "overview")

  return (
    <div className="space-y-6">
      <section aria-labelledby="project-latest" className="rounded-lg border border-border bg-card p-4 sm:p-5">
        <h2 id="project-latest" className="text-sm font-medium">
          Latest result
        </h2>
        {latest ? (
          <>
            <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-base">
              <VerdictLabel verdict={latest.verdict} />
              <span>{latestInWords(latest)}</span>
            </p>
            <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Figure label="Privacy score" value={`${Math.round(latest.privacy_score)} / 100`} />
              <Figure label="Risk Index" value={latest.risk_index.toFixed(3)} />
              <Figure label="Values leaked" value={String(latest.leaked_secrets)} />
              <Figure label="Tested on" value={formatStamp(latest.created_at)} />
            </dl>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button asChild>
                <Link to={`/runs/${latest.id}`}>
                  Open the result <ArrowRight />
                </Link>
              </Button>
              {canWrite && (
                <Button variant="outline" onClick={() => onOpen("audit")}>
                  <Play /> Run another test
                </Button>
              )}
            </div>
          </>
        ) : (
          <>
            <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
              This project has no result yet. An untested agent is not counted as clean. Run a ready-made scenario to
              see what a result looks like, or connect your own agent so its runs arrive here.
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {canWrite && (
                <Button onClick={() => onOpen("audit")}>
                  <Play /> Run a first test
                </Button>
              )}
              <Button variant="outline" onClick={() => onOpen("connect")}>
                <Plug /> Connect your agent
              </Button>
            </div>
          </>
        )}
      </section>

      <section aria-labelledby="project-areas">
        <h2 id="project-areas" className="mb-2 text-sm font-medium">
          In this project
        </h2>
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {others.map((t) => {
            const Icon = ICONS[t.id] ?? Rows3
            return (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => onOpen(t.id)}
                  className="flex h-full w-full items-start gap-3 rounded-lg border border-border bg-card p-4 text-left hover:border-foreground/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0">
                    <span className="block text-sm font-medium">
                      {t.label}
                      {t.id === "runs" ? ` (${project.run_count ?? runs.length})` : ""}
                    </span>
                    <span className="mt-0.5 block text-[13px] text-muted-foreground">{t.about}</span>
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </section>
    </div>
  )
}
