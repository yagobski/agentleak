// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { api, type AdminRun } from "@/lib/api"
import { DataTable, type Column, type SortState } from "@/components/DataTable"
import { Section } from "@/components/Section"
import { VerdictLabel } from "@/features/Chips"
import { Filter, LoadError, num, OwnerLink, selectClass, Skeleton, useLoad, When, type TabProps } from "./shared"

const PAGE = 50
const PERIODS = { "": 0, "1": 86400, "7": 7 * 86400, "30": 30 * 86400 } as const

export function Runs({ version, openAccount }: TabProps) {
  const [draft, setDraft] = useState("")
  const [q, setQ] = useState("")
  const [verdict, setVerdict] = useState("")
  const [gate, setGate] = useState("")
  const [period, setPeriod] = useState<keyof typeof PERIODS>("")
  const [page, setPage] = useState(0)
  const [sort, setSort] = useState<SortState>({ id: "created_at", dir: "desc" })

  useEffect(() => {
    const t = window.setTimeout(() => {
      setQ(draft.trim())
      setPage(0)
    }, 300)
    return () => window.clearTimeout(t)
  }, [draft])

  const { data, error, busy, retry } = useLoad(
    () =>
      api.adminRuns({
        q: q || undefined,
        verdict: verdict || undefined,
        gate: gate || undefined,
        since: period ? Math.floor(Date.now() / 1000) - PERIODS[period] : undefined,
        sort: sort?.id,
        dir: sort?.dir,
        limit: PAGE,
        offset: page * PAGE,
      }),
    JSON.stringify([version, q, verdict, gate, period, page, sort]),
  )
  if (!data) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />

  const pick = (set: (v: string) => void) => (e: { target: { value: string } }) => {
    set(e.target.value)
    setPage(0)
  }
  const columns: Column<AdminRun>[] = [
    {
      id: "project",
      header: "Project",
      value: (r) => r.project_name,
      cell: (r) => (
        <span className="block max-w-[16rem]">
          <span className="block truncate font-medium" title={r.project_name}>{r.project_name}</span>
          <span className="block break-all font-mono text-[11px] text-muted-foreground">{r.id}</span>
        </span>
      ),
    },
    { id: "owner", header: "Owner", sortable: false, hideBelow: "md", value: (r) => r.owner_email, cell: (r) => <OwnerLink id={r.owner_id} email={r.owner_email} openAccount={openAccount} /> },
    { id: "verdict", header: "Verdict", value: (r) => r.verdict, cell: (r) => <VerdictLabel verdict={r.verdict} /> },
    { id: "risk_index", header: "Risk Index", align: "right", hideBelow: "sm", value: (r) => r.risk_index, cell: (r) => <span className="tnum">{r.risk_index.toFixed(3)}</span> },
    { id: "leaked_secrets", header: "Leaked", align: "right", hideBelow: "sm", value: (r) => r.leaked_secrets, cell: (r) => num(r.leaked_secrets) },
    { id: "gate", header: "Gate", sortable: false, hideBelow: "lg", value: (r) => (r.blocked ? "blocked" : "passed"), cell: (r) => (r.blocked ? <span className="font-medium text-sev-l4">Blocked</span> : <span className="text-muted-foreground">Passed</span>) },
    { id: "source", header: "Source", sortable: false, hideBelow: "xl", value: (r) => r.source, cell: (r) => <span className="break-all text-[13px] text-muted-foreground">{r.source}</span> },
    { id: "created_at", header: "Stored", value: (r) => r.created_at, cell: (r) => <When at={r.created_at} /> },
  ]

  return (
    <div className="grid min-w-0 gap-4">
      <LoadError error={error} retry={retry} />
      <Section title="Runs" description="Every account's runs. A report opens only from its owner's workspace.">
        <DataTable
          caption="Runs of every account"
          columns={columns}
          rows={data.items}
          rowKey={(r) => r.id}
          manual={{
            sort,
            onSort: (s) => {
              setSort(s)
              setPage(0)
            },
            total: data.total,
            page,
            pageSize: PAGE,
            onPage: setPage,
            busy,
          }}
          empty={q || verdict || gate || period ? "No run matches these filters." : "No run stored yet."}
          toolbar={
            <>
              <Filter value={draft} onChange={setDraft} label="Run, agent, project or owner" />
              <select aria-label="Verdict" value={verdict} onChange={pick(setVerdict)} className={selectClass}>
                <option value="">All verdicts</option>
                {["Pass", "Conditional pass", "High risk", "Fail"].map((v) => <option key={v}>{v}</option>)}
              </select>
              <select aria-label="Gate" value={gate} onChange={pick(setGate)} className={selectClass}>
                <option value="">Any gate result</option>
                <option value="blocked">Blocked</option>
                <option value="passed">Passed</option>
              </select>
              <select aria-label="Period" value={period} onChange={pick((v) => setPeriod(v as keyof typeof PERIODS))} className={selectClass}>
                <option value="">Any time</option>
                <option value="1">Last 24 hours</option>
                <option value="7">Last 7 days</option>
                <option value="30">Last 30 days</option>
              </select>
            </>
          }
        />
      </Section>
    </div>
  )
}
