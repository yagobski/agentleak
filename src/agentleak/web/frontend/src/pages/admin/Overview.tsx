// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useState, type ReactNode } from "react"
import { api, type AdminDailyUsage, type AdminEndpointUsage, type AdminRun, type Report } from "@/lib/api"
import { verdictColor } from "@/lib/format"
import { Button } from "@/components/ui/button"
import { DataTable, type Column } from "@/components/DataTable"
import { Section } from "@/components/Section"
import { VerdictLabel } from "@/features/Chips"
import { DayChart, type DayMetric } from "./DayChart"
import { Choice, LoadError, num, OwnerLink, plural, Skeleton, useLoad, When, type TabProps } from "./shared"

const VERDICTS: Report["verdict"][] = ["Pass", "Conditional pass", "High risk", "Fail"]
const share = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0)

function Figure({ label, value, note }: { label: string; value: ReactNode; note: ReactNode }) {
  return (
    <div className="min-w-0 rounded-lg border border-border bg-card px-4 py-3.5">
      <dt className="text-[13px] text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-[26px] font-semibold leading-tight tracking-tight">{value}</dd>
      <dd className="mt-1 text-xs text-muted-foreground">{note}</dd>
    </div>
  )
}

/** One row of a horizontal bar list: the number is written, the bar compares. */
function BarRow({ label, n, of, color }: { label: ReactNode; n: number; of: number; color?: string }) {
  return (
    <li className="grid gap-1.5">
      <span className="flex items-baseline justify-between gap-3 text-sm">
        <span>{label}</span>
        <span className="whitespace-nowrap tnum">
          {n.toLocaleString("en-US")} <span className="text-muted-foreground">({share(n, of)}%)</span>
        </span>
      </span>
      <span aria-hidden className="block h-2 overflow-hidden rounded bg-muted">
        <span className="block h-full rounded bg-primary dark:bg-primary/80" style={{ width: `${of ? (100 * n) / of : 0}%`, backgroundColor: color }} />
      </span>
    </li>
  )
}

const runColumns = (openAccount: (uid: string) => void): Column<AdminRun>[] => [
  { id: "project", header: "Project", value: (r) => r.project_name, cell: (r) => (
    <span className="block w-0 min-w-full">
      <span className="block truncate font-medium" title={r.project_name}>{r.project_name}</span>
      <OwnerLink id={r.owner_id} email={r.owner_email} openAccount={openAccount} />
    </span>
  ), className: "w-full" },
  { id: "verdict", header: "Verdict", value: (r) => r.verdict, cell: (r) => <VerdictLabel verdict={r.verdict} /> },
  { id: "stored", header: "Stored", value: (r) => r.created_at, cell: (r) => <When at={r.created_at} /> },
]

const endpointColumns: Column<AdminEndpointUsage>[] = [
  { id: "endpoint", header: "Endpoint", value: (e) => e.endpoint, cell: (e) => <code className="break-all font-mono text-[12px]">{e.endpoint}</code> },
  { id: "count", header: "Calls", value: (e) => e.count, align: "right", cell: (e) => num(e.count) },
  { id: "projects", header: "Projects", value: (e) => e.projects, align: "right", hideBelow: "sm", cell: (e) => num(e.projects) },
  { id: "last", header: "Last call", value: (e) => e.last_called_at, cell: (e) => <When at={e.last_called_at} /> },
]

const dayColumns: Column<AdminDailyUsage>[] = [
  { id: "date", header: "Day (UTC)", value: (d) => d.date, cell: (d) => <span className="whitespace-nowrap tnum">{d.date}</span> },
  { id: "runs", header: "Runs", value: (d) => d.runs, align: "right", cell: (d) => num(d.runs) },
  { id: "blocked_runs", header: "Blocked", value: (d) => d.blocked_runs, align: "right", cell: (d) => num(d.blocked_runs) },
  { id: "signups", header: "Sign-ups", value: (d) => d.signups, align: "right", cell: (d) => num(d.signups) },
  { id: "api_calls", header: "Agent API", value: (d) => d.api_calls, align: "right", cell: (d) => num(d.api_calls) },
  { id: "code_scans", header: "Scans", value: (d) => d.code_scans, align: "right", hideBelow: "sm", cell: (d) => num(d.code_scans) },
]

export function Overview({ version, openAccount, openRuns }: TabProps & { openRuns: () => void }) {
  const [days, setDays] = useState<"14" | "30" | "90">("30")
  const [metric, setMetric] = useState<DayMetric>("runs")
  const [asTable, setAsTable] = useState(false)
  const overview = useLoad(api.adminOverview, `${version}`)
  const usage = useLoad(() => api.adminUsage(Number(days)), `${version}/${days}`)
  const o = overview.data
  const u = usage.data

  if (!o) return overview.error ? <LoadError {...overview} /> : <Skeleton rows={8} />
  const unverdicted = Object.keys(o.verdict_counts).filter((v) => !VERDICTS.includes(v as Report["verdict"]))

  return (
    <div className="grid min-w-0 gap-5">
      <LoadError {...overview} />
      <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Figure label="Accounts" value={num(o.users)} note={`${o.week.signups} new in 7 days, ${o.week.signups_before} the week before`} />
        <Figure label="Active in 7 days" value={num(o.week.active_accounts)} note={`${share(o.week.active_accounts, o.users)}% of accounts signed in or ran a test`} />
        <Figure label="Runs in 7 days" value={num(o.week.runs)} note={`${o.week.runs_before} the week before, ${o.runs.toLocaleString("en-US")} in all`} />
        <Figure label="Blocked in 7 days" value={num(o.week.blocked_runs)} note={o.week.runs ? `${share(o.week.blocked_runs, o.week.runs)}% of that week's runs` : "No run this week"} />
      </dl>

      <Section
        title="Activity"
        actions={
          <>
            <Choice label="Period" value={days} onChange={setDays} options={[{ id: "14", label: "14 days" }, { id: "30", label: "30 days" }, { id: "90", label: "90 days" }]} />
            <Button size="sm" variant="outline" aria-pressed={asTable} onClick={() => setAsTable(!asTable)}>
              {asTable ? "Show chart" : "Show table"}
            </Button>
          </>
        }
      >
        {usage.error && <div className="p-4"><LoadError {...usage} /></div>}
        {u &&
          (asTable ? (
            <DataTable caption="Activity per day" columns={dayColumns} rows={u.daily} rowKey={(d) => d.date} initialSort={{ id: "date", dir: "desc" }} exportName="daily-activity" pageSize={14} />
          ) : (
            <>
              <div className="px-4 pt-3">
                <Choice
                  label="Measure"
                  value={metric}
                  onChange={setMetric}
                  options={[
                    { id: "runs", label: "Runs" },
                    { id: "signups", label: "Sign-ups" },
                    { id: "api_calls", label: "Agent API calls" },
                    { id: "code_scans", label: "Code scans" },
                  ]}
                />
              </div>
              <DayChart days={u.daily} metric={metric} />
            </>
          ))}
      </Section>

      <div className="grid min-w-0 gap-5 lg:grid-cols-2">
        <Section title="From sign-up to first run" description="How far accounts get, since the start.">
          <ul className="grid gap-4 p-4">
            <BarRow label="Signed up" n={o.users} of={o.users} />
            <BarRow label="Have a project" n={o.accounts_with_project} of={o.users} />
            <BarRow label="Have stored a run" n={o.accounts_with_run} of={o.users} />
          </ul>
        </Section>
        <Section
          title="Verdicts"
          description={o.avg_privacy_score != null ? `Mean privacy score ${Math.round(o.avg_privacy_score)} over ${plural(o.runs, "run")}, all scenarios together.` : "No run stored yet."}
        >
          <ul className="grid gap-4 p-4">
            {VERDICTS.map((v) => (
              <BarRow key={v} label={v} n={o.verdict_counts[v] ?? 0} of={o.runs} color={verdictColor(v)} />
            ))}
            {unverdicted.map((v) => (
              <BarRow key={v} label={v} n={o.verdict_counts[v]} of={o.runs} color="hsl(var(--muted-foreground))" />
            ))}
          </ul>
        </Section>
      </div>

      <div className="grid min-w-0 gap-5 xl:grid-cols-2">
        <Section title="Latest runs" actions={<Button size="sm" variant="outline" onClick={openRuns}>All runs</Button>}>
          <DataTable caption="Latest runs, all accounts" columns={runColumns(openAccount)} rows={o.recent_runs.slice(0, 8)} rowKey={(r) => r.id} empty="No run stored yet." />
        </Section>
        <Section title="Agent API" description={`${plural(o.api_calls_total, "call")} in all, ${o.api_calls_24h} in 24 hours.`}>
          <DataTable caption="Agent API calls per endpoint" columns={endpointColumns} rows={u?.endpoints ?? []} rowKey={(e) => e.endpoint} pageSize={8} empty={u ? "No agent has called the API yet." : "Loading"} />
        </Section>
      </div>
    </div>
  )
}
