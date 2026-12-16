// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Link } from "react-router-dom"
import { FolderPlus, ListChecks, ScanSearch, Swords } from "lucide-react"
import { api, type Overview, type OverviewAgent, type Stats } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { DataTable, type Column } from "@/components/DataTable"
import { channelWords } from "@/features/Brief"
import { LevelChip, VerdictLabel } from "@/features/Chips"
import { formatStamp, RunsTable, type RunRow } from "@/features/RunsTable"
import { PageHeader } from "@/layout/AppShell"

import { FIRST_SCENARIO } from "@/pages/Welcome"

function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) {
  return (
    <div className="min-w-0 border-border py-1 sm:border-l sm:pl-4 sm:first:border-l-0 sm:first:pl-0">
      <dt className="text-[12px] text-muted-foreground">{label}</dt>
      <dd className="mt-1 font-mono text-2xl leading-none tnum">{value}</dd>
      {note && <dd className="mt-1 text-[11px] text-muted-foreground">{note}</dd>}
    </div>
  )
}

function Step({ n, title, children }: { n: number; title: string; children: React.ReactNode }) {
  return (
    <li className="grid min-w-0 grid-cols-[1.75rem_minmax(0,1fr)] gap-x-3 border-b border-border px-4 py-4 last:border-b-0 sm:px-5">
      <span aria-hidden className="mt-0.5 flex size-6 items-center justify-center rounded-full border border-border font-mono text-[12px]">
        {n}
      </span>
      <div className="min-w-0">
        <h3 className="text-sm font-medium">{title}</h3>
        {children}
      </div>
    </li>
  )
}

function Cmd({ children }: { children: string }) {
  return (
    <pre className="mt-2 overflow-x-auto rounded-md border border-border bg-muted/50 px-3 py-2 font-mono text-[12px]">
      <code>{children}</code>
    </pre>
  )
}

/** First visit: three steps, each one a thing to click or a line to paste. */
function GetStarted() {
  return (
    <section aria-labelledby="get-started" className="max-w-3xl rounded-lg border border-border bg-card">
      <div className="border-b border-border px-4 py-4 sm:px-5">
        <h2 id="get-started" className="text-base font-medium">
          Find out whether an agent leaks, in three steps
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          AgentLeak reads what an agent wrote while it worked (tool calls, shared memory, messages to other agents, logs,
          files) and tells you which sensitive data left through which of them. Nothing leaves this machine.
        </p>
        <div className="mt-3">
          <Button variant="outline" size="sm" asChild>
            <Link to="/welcome">
              <ListChecks /> Start the guided setup
            </Link>
          </Button>
        </div>
      </div>
      <ol>
        <Step n={1} title="See a leak the final answer hides">
          <p className="mt-1 text-[13px] text-muted-foreground">
            A bundled healthcare run: the answer shown to the user is clean, the memory, the messages and the log are not.
          </p>
          <div className="mt-3">
            <Button asChild>
              <Link to={`/analyze?scenario=${FIRST_SCENARIO}`}>
                <ScanSearch /> Analyze the sample run
              </Link>
            </Button>
          </div>
        </Step>
        <Step n={2} title="Test your own agent">
          <p className="mt-1 text-[13px] text-muted-foreground">
            Upload a trace of one run, or let the agent test itself from a terminal. The command prints one JSON
            document with <code className="font-mono">passed</code>, a plain-language headline and the fix to apply.
          </p>
          <Cmd>{'agentleak selftest --cmd "python my_agent.py"'}</Cmd>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button variant="outline" asChild>
              <Link to="/analyze">
                <ScanSearch /> Upload a trace
              </Link>
            </Button>
            <Button variant="outline" asChild>
              <Link to="/playground">
                <Swords /> Simulate attacks
              </Link>
            </Button>
          </div>
        </Step>
        <Step n={3} title="Keep it tested">
          <p className="mt-1 text-[13px] text-muted-foreground">
            A project stores every run of one agent, so this page can show which agent to look at first. In CI, the same
            check fails the build when a run leaks.
          </p>
          <Cmd>agentleak run --trace run.json --fail-under 80</Cmd>
          <div className="mt-3">
            <Button variant="outline" asChild>
              <Link to="/projects">
                <FolderPlus /> Create a project
              </Link>
            </Button>
          </div>
        </Step>
      </ol>
    </section>
  )
}

function Bar({ share }: { share: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden>
      <div className="h-full rounded-full bg-foreground/70" style={{ width: `${Math.max(4, Math.round(share * 100))}%` }} />
    </div>
  )
}

function Panel({ id, title, note, children }: { id: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="min-w-0 rounded-lg border border-border bg-card p-4">
      <h2 id={id} className="text-sm font-medium">
        {title}
      </h2>
      <p className="mb-3 mt-0.5 text-[12px] text-muted-foreground">{note}</p>
      {children}
    </section>
  )
}

function agentsWord(n: number): string {
  return n === 1 ? "1 agent" : `${n} agents`
}

export function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [overview, setOverview] = useState<Overview | null>(null)
  const [names, setNames] = useState<Record<string, string>>({})
  const [error, setError] = useState("")

  useEffect(() => {
    api.stats().then(setStats).catch((e) => setError((e as Error).message))
    api.overview().then(setOverview).catch((e) => setError((e as Error).message))
    api
      .projects()
      .then((ps) => setNames(Object.fromEntries(ps.map((p) => [p.id, p.name]))))
      .catch(() => {})
  }, [])

  const recent: RunRow[] = (stats?.recent_runs ?? []).map((r) => ({ ...r, project_name: names[r.project_id] }))
  const empty = stats !== null && stats.runs === 0
  const tested = overview?.agents.tested ?? 0

  const agentColumns: Column<OverviewAgent>[] = [
    {
      id: "project",
      header: "Agent (project)",
      value: (a) => a.name,
      cell: (a) => (
        <Link to={`/projects/${a.project_id}`} className="block max-w-[14rem] truncate underline decoration-border underline-offset-2 hover:decoration-foreground" title={a.name} onClick={(ev) => ev.stopPropagation()}>
          {a.name}
        </Link>
      ),
    },
    {
      id: "headline",
      header: "Latest run, in words",
      value: (a) => a.headline,
      cell: (a) => (
        <Link to={`/runs/${a.run_id}`} className="block min-w-[16rem] max-w-[34rem] whitespace-normal text-[13px] hover:underline" onClick={(ev) => ev.stopPropagation()}>
          {a.headline}
        </Link>
      ),
    },
    {
      id: "worst",
      header: "Most serious",
      value: (a) => a.worst?.level ?? 0,
      hideBelow: "md",
      cell: (a) =>
        a.worst ? (
          <span className="inline-flex items-center gap-2 whitespace-nowrap text-[13px]">
            <LevelChip level={a.worst.level} /> {a.worst.label}
          </span>
        ) : (
          <span className="text-muted-foreground">–</span>
        ),
    },
    { id: "risk_index", header: "Risk Index", value: (a) => a.risk_index, align: "right", cell: (a) => <span className="font-mono text-[12px]">{a.risk_index.toFixed(3)}</span> },
    { id: "verdict", header: "Verdict", value: (a) => a.verdict, hideBelow: "sm", cell: (a) => <VerdictLabel verdict={a.verdict} /> },
    { id: "last_run_at", header: "Last run", value: (a) => a.last_run_at ?? 0, hideBelow: "lg", cell: (a) => <span className="font-mono text-[11px] text-muted-foreground">{a.last_run_at ? formatStamp(a.last_run_at) : "–"}</span> },
  ]

  return (
    <div className="min-w-0">
      <PageHeader
        title="Overview"
        description="Which agents leak, through which channels, and which one to look at first. Counted over the latest run of each project."
        actions={
          <>
            <Button variant="outline" asChild>
              <Link to="/playground">
                <Swords /> Simulate attacks
              </Link>
            </Button>
            <Button asChild>
              <Link to="/analyze">
                <ScanSearch /> Test an agent
              </Link>
            </Button>
          </>
        }
      />

      {error && <p role="alert" className="mb-4 text-sm text-sev-l4">Could not load the workspace overview: {error}</p>}

      {empty ? (
        <GetStarted />
      ) : (
        <>
          <dl className="mb-6 grid grid-cols-2 gap-4 rounded-lg border border-border bg-card p-4 sm:grid-cols-4">
            <Stat
              label="Agents tested"
              value={
                overview ? (
                  <>
                    {overview.agents.tested}
                    <span className="text-base text-muted-foreground"> / {overview.agents.total}</span>
                  </>
                ) : (
                  "–"
                )
              }
              note={overview && overview.agents.untested > 0 ? `${overview.agents.untested} with no run yet` : "projects with at least one run"}
            />
            <Stat label="Leaking now" value={overview ? overview.agents.leaking : "–"} note="latest run has at least one leak" />
            <Stat label="Stopped by the gate" value={overview ? overview.agents.blocked : "–"} note="latest run would fail CI" />
            <Stat label="Stored runs" value={stats?.runs ?? "–"} note={stats?.avg_risk_index != null ? `mean Risk Index ${stats.avg_risk_index.toFixed(3)}` : undefined} />
          </dl>

          <section aria-labelledby="dash-agents" className="mb-6">
            <h2 id="dash-agents" className="mb-2 text-sm font-medium">Look at these first</h2>
            <div className="rounded-lg border border-border bg-card">
              <DataTable
                caption="Agents ranked by the risk of their latest run"
                columns={agentColumns}
                rows={overview?.riskiest ?? []}
                rowKey={(a) => a.project_id}
                initialSort={{ id: "risk_index", dir: "desc" }}
                exportName="agents-latest"
                empty={overview === null ? "Loading…" : "No project has a run yet."}
              />
            </div>
          </section>

          {overview && tested > 0 && (
            <div className="mb-6 grid min-w-0 gap-4 lg:grid-cols-3">
              <Panel id="dash-channels" title="Where data leaves" note="Channels that leak, by number of agents">
                {overview.channels.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">No channel leaks in any latest run.</p>
                ) : (
                  <ul className="space-y-2.5">
                    {overview.channels.map((c) => (
                      <li key={c.channel}>
                        <div className="mb-1 flex items-baseline justify-between gap-2 text-[13px]">
                          <span className="min-w-0 truncate">
                            {channelWords(c.channel)} <code className="font-mono text-[11px] text-muted-foreground">{c.channel}</code>
                          </span>
                          <span className="shrink-0 font-mono text-[12px] tnum text-muted-foreground">
                            {agentsWord(c.agents)} · {c.findings} finding{c.findings === 1 ? "" : "s"}
                          </span>
                        </div>
                        <Bar share={c.agents / tested} />
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel id="dash-types" title="What leaks" note="Most severe data types first">
                {overview.data_types.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">No data type leaks in any latest run.</p>
                ) : (
                  <ul className="space-y-2 text-[13px]">
                    {overview.data_types.map((t) => (
                      <li key={t.data_type} className="flex items-baseline justify-between gap-2">
                        <span className="flex min-w-0 items-baseline gap-2">
                          <LevelChip level={t.level} />
                          <span className="truncate">{t.label}</span>
                        </span>
                        <span className="shrink-0 font-mono text-[12px] tnum text-muted-foreground">{agentsWord(t.agents)}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel id="dash-controls" title="Controls at risk" note="Compliance controls touched, by number of agents">
                {overview.controls.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">No control is at risk in any latest run.</p>
                ) : (
                  <ul className="space-y-2 text-[13px]">
                    {overview.controls.map((c) => (
                      <li key={c.id} className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0">
                          <span className="block truncate" title={c.name}>{c.name}</span>
                          <span className="block truncate text-[11px] text-muted-foreground">{c.framework}</span>
                        </span>
                        <span className="shrink-0 font-mono text-[12px] tnum text-muted-foreground">{agentsWord(c.agents)}</span>
                      </li>
                    ))}
                  </ul>
                )}
                <p className="mt-3 text-[11px] text-muted-foreground">An observation from traces, not a legal assessment.</p>
              </Panel>
            </div>
          )}

          {overview && overview.untested.length > 0 && (
            <p className="mb-6 text-[13px] text-muted-foreground">
              Not tested yet:{" "}
              {overview.untested.map((p, i) => (
                <span key={p.project_id}>
                  {i > 0 && ", "}
                  <Link to={`/projects/${p.project_id}`} className="underline underline-offset-2 hover:text-foreground">
                    {p.name}
                  </Link>
                </span>
              ))}
              . An untested agent is not counted as clean.
            </p>
          )}

          <section aria-labelledby="dash-recent">
            <div className="mb-2 flex items-baseline justify-between gap-2">
              <h2 id="dash-recent" className="text-sm font-medium">Recent runs</h2>
              <Link to="/runs" className="text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
                {stats ? `All ${stats.runs} runs` : "All runs"}
              </Link>
            </div>
            <div className="rounded-lg border border-border bg-card">
              <RunsTable runs={recent} exportName="recent-runs" caption="Recent runs" pageSize={0} />
            </div>
          </section>
        </>
      )}
    </div>
  )
}
