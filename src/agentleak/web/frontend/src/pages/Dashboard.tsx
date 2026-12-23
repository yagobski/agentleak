// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Activity, ArrowRight, Bot, CircleAlert, FileUp, FolderPlus, Play, ScanSearch, ShieldX, Terminal, type LucideIcon } from "lucide-react"
import { api, type Overview, type OverviewAgent, type Stats } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { DataTable, type Column } from "@/components/DataTable"
import { channelWords } from "@/features/Brief"
import { LevelChip, VerdictLabel } from "@/features/Chips"
import { formatStamp, RunsTable, type RunRow } from "@/features/RunsTable"
import { TraceGraphic } from "@/features/TraceGraphic"
import { NewProjectDialog } from "./Projects"
import { PageHeader } from "@/layout/AppShell"

import { FIRST_SCENARIO } from "@/pages/Welcome"

function Stat({ label, value, note, icon: Icon, tone = "text-primary" }: {
  label: string; value: React.ReactNode; note?: string; icon: LucideIcon; tone?: string
}) {
  return (
    <div className="min-w-0 rounded-lg border bg-card p-4 lg:p-5">
      <dt className="flex items-center gap-2 text-sm font-medium">
        <Icon className={"size-[18px] shrink-0 " + tone} aria-hidden />{label}
      </dt>
      <dd className="mt-3 text-3xl font-semibold leading-none tracking-tight tnum">{value}</dd>
      {note && <dd className="mt-2 text-xs text-muted-foreground">{note}</dd>}
    </div>
  )
}

function GetStarted() {
  const navigate = useNavigate()
  return (
    <div className="space-y-5">
      <section className="relative isolate overflow-hidden rounded-lg border bg-card p-6 lg:p-9">
        <div className="absolute inset-y-0 right-0 -z-10 hidden w-[46%] bg-[radial-gradient(ellipse_at_center,hsl(var(--primary)/.16),transparent_72%)] lg:block">
          <TraceGraphic />
        </div>
        <div className="max-w-lg lg:w-[53%]">
          <div className="mb-4 flex items-center gap-2 text-sm font-semibold text-primary"><ScanSearch className="size-5" /> Sample analysis</div>
          <h2 className="text-2xl font-semibold tracking-tight lg:text-3xl">See where sensitive data goes</h2>
          <p className="mb-6 mt-2 text-[15px] leading-relaxed text-muted-foreground">
            Follow a synthetic patient record through a healthcare agent. See what leaked into tools, messages and memory even though the final answer was clean.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button asChild><Link to={"/analyze?scenario=" + FIRST_SCENARIO}><Play /> Analyze sample</Link></Button>
            <Button asChild variant="outline"><Link to="/welcome">Guided setup <ArrowRight /></Link></Button>
          </div>
        </div>
      </section>
      <div className="grid gap-5 sm:grid-cols-2">
        <section className="flex flex-col items-start rounded-lg border bg-card p-6">
          <FileUp className="mb-4 size-6 text-primary" />
          <h2 className="text-lg font-semibold">Check a recorded trace</h2>
          <p className="mb-5 mt-1 flex-1 text-sm leading-relaxed text-muted-foreground">Upload a JSON file for the workspace server to analyze. Use synthetic data on hosted workspaces.</p>
          <Button asChild variant="outline"><Link to="/analyze?input=file">Upload a trace <ArrowRight /></Link></Button>
        </section>
        <section className="flex flex-col items-start rounded-lg border bg-card p-6">
          <FolderPlus className="mb-4 size-6 text-primary" />
          <h2 className="text-lg font-semibold">Track an agent over time</h2>
          <p className="mb-5 mt-1 flex-1 text-sm leading-relaxed text-muted-foreground">Connect your agent to a project, save its runs and compare results after each change.</p>
          <NewProjectDialog onCreated={p => navigate("/projects/" + p.id)} />
        </section>
      </div>
      <details className="rounded-lg border bg-card px-5 text-sm">
        <summary className="cursor-pointer py-4 font-medium"><Terminal className="mx-2 inline size-4" /> Run checks from the terminal</summary>
        <p>Test an agent locally</p>
        <pre className="my-3 overflow-auto rounded-md bg-muted p-3 text-xs">agentleak selftest --cmd "python my_agent.py"</pre>
        <p>Fail a CI build below a privacy score of 80</p>
        <pre className="my-3 overflow-auto rounded-md bg-muted p-3 text-xs">agentleak run --trace run.json --fail-under 80</pre>
      </details>
    </div>
  )
}

function Bar({ share }: { share: number }) {
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted" aria-hidden>
      <div className="h-full rounded-full bg-primary" style={{ width: `${share * 100}%` }} />
    </div>
  )
}

function Panel({ id, title, note, children }: { id: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="min-w-0 rounded-lg border border-border bg-card p-5">
      <h2 id={id} className="text-sm font-medium">
        {title}
      </h2>
      <p className="mb-4 mt-1 text-[13px] text-muted-foreground">{note}</p>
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
  const findings = overview?.channels.reduce((total, c) => total + c.findings, 0) ?? 0
  const [expanded, setExpanded] = useState(false)

  const agentColumns: Column<OverviewAgent>[] = [
    {
      id: "project",
      header: "Agent",
      value: (a) => a.name,
      cell: (a) => (
        <Link to={`/projects/${a.project_id}`} className="block max-w-[31vw] truncate font-semibold hover:underline sm:max-w-[12rem]" title={a.name} onClick={(ev) => ev.stopPropagation()}>
          {a.name}
        </Link>
      ),
    },
    {
      id: "headline",
      header: "Latest run summary",
      hideBelow: "sm",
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
      hideBelow: "xl",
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
    { id: "verdict", header: "Verdict", value: (a) => a.verdict, cell: (a) => <Link to={"/runs/" + a.run_id}><VerdictLabel verdict={a.verdict} /></Link> },
    { id: "last_run_at", header: "Last run", value: (a) => a.last_run_at ?? 0, hideBelow: "2xl", cell: (a) => <span className="font-mono text-[11px] text-muted-foreground">{a.last_run_at ? formatStamp(a.last_run_at) : "–"}</span> },
  ]

  return (
    <div className="min-w-0">
      <PageHeader
        title="Overview"
        description={empty ? "Start with a sample or test your own agent." : "Privacy risks from the latest run of each project."}
        actions={!empty && (
          <Button asChild><Link to="/analyze"><ScanSearch /> Test an agent</Link></Button>
        )}
      />

      {error && <p role="alert" className="mb-4 text-sm text-sev-l4">Could not load the workspace overview: {error}</p>}

      {!stats && !error ? <div aria-busy="true" aria-label="Loading overview" className="h-40 rounded-lg bg-muted motion-safe:animate-pulse" /> : empty ? (
        <GetStarted />
      ) : (
        <>
          <dl className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
            <Stat
              icon={Bot} label="Agents tested"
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
              note={overview && overview.agents.untested > 0 ? `${overview.agents.untested} with no run yet` : "All projects tested"}
            />
            <Stat icon={CircleAlert} tone="text-sev-l3" label="Agents leaking" value={overview ? overview.agents.leaking : "–"} note="At least one leak" />
            <Stat icon={ShieldX} tone="text-sev-l4" label="Blocked agents" value={overview ? overview.agents.blocked : "–"} note="Failed the CI gate" />
            <Stat icon={Activity} label="Stored runs" value={stats?.runs ?? "–"} note={stats?.avg_risk_index != null ? `Mean Risk Index ${stats.avg_risk_index.toFixed(3)}` : undefined} />
          </dl>

          <section aria-labelledby="dash-agents" className="mb-6">
            <div className="rounded-lg border border-border bg-card">
              <DataTable
                toolbar={<h2 id="dash-agents" className="text-sm">Agent risk</h2>}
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
            <div className="mb-6 grid min-w-0 gap-4 xl:grid-cols-3">
              <Panel id="dash-channels" title="Leak channels" note="Findings across the latest runs">
                {overview.channels.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">No channel leaks in any latest run.</p>
                ) : (
                  <ul className="space-y-2.5">
                    {overview.channels.map((c) => (
                      <li key={c.channel}>
                        <div className="mb-1 flex items-baseline justify-between gap-2 text-[13px]">
                          <span className="min-w-0 first-letter:uppercase" title={c.channel}>
                            {channelWords(c.channel)}
                          </span>
                          <span className="shrink-0 font-mono text-[12px] tnum text-muted-foreground">
                            {agentsWord(c.agents)} · {c.findings} finding{c.findings === 1 ? "" : "s"}
                          </span>
                        </div>
                        <Bar share={c.findings / (findings || 1)} />
                      </li>
                    ))}
                  </ul>
                )}
              </Panel>

              <Panel id="dash-types" title="Exposed data" note="Highest severity first">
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

              <Panel id="dash-controls" title="Controls at risk" note="Based on observed disclosures">
                {overview.controls.length === 0 ? (
                  <p className="text-[13px] text-muted-foreground">No control is at risk in any latest run.</p>
                ) : (
                  <ul className="space-y-2 text-[13px]">
                    {overview.controls.slice(0, expanded ? undefined : 4).map((c) => (
                      <li key={c.id} className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0">
                          <span className="block" title={c.name}>{c.name}</span>
                          <span className="block truncate text-[11px] text-muted-foreground">{c.framework}</span>
                        </span>
                        <span className="shrink-0 font-mono text-[12px] tnum text-muted-foreground">{agentsWord(c.agents)}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {overview.controls.length > 4 && (
                  <button className="mt-3 text-sm font-medium text-primary" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
                    {expanded ? "Show fewer" : "Show all " + overview.controls.length + " controls"}
                  </button>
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
