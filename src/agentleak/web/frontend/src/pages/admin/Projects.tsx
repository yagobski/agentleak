// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useMemo, useState } from "react"
import { api, type AdminProjectUsage } from "@/lib/api"
import { DataTable, type Column } from "@/components/DataTable"
import { Section } from "@/components/Section"
import { Filter, LoadError, num, OwnerLink, Skeleton, useLoad, When, type TabProps } from "./shared"

const lastSeen = (p: AdminProjectUsage) => Math.max(p.last_run_at ?? 0, p.last_api_call_at ?? 0) || null

export function Projects({ version, openAccount }: TabProps) {
  const { data, error, retry } = useLoad(() => api.adminUsage(1), `${version}`)
  const [query, setQuery] = useState("")
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (data?.projects ?? []).filter((p) => `${p.name} ${p.owner_email} ${p.id}`.toLowerCase().includes(q))
  }, [data, query])
  if (!data) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />

  const columns: Column<AdminProjectUsage>[] = [
    {
      id: "project",
      header: "Project",
      value: (p) => p.name,
      cell: (p) => (
        <span className="block max-w-[18rem]">
          <span className="block truncate font-medium" title={p.name}>{p.name}</span>
          <span className="md:hidden"><OwnerLink id={p.owner_id} email={p.owner_email} openAccount={openAccount} /></span>
        </span>
      ),
    },
    { id: "owner", header: "Owner", value: (p) => p.owner_email, hideBelow: "md", cell: (p) => <OwnerLink id={p.owner_id} email={p.owner_email} openAccount={openAccount} /> },
    { id: "runs", header: "Runs", value: (p) => p.run_count, align: "right", cell: (p) => num(p.run_count) },
    { id: "blocked", header: "Blocked", value: (p) => p.blocked_runs, align: "right", cell: (p) => num(p.blocked_runs) },
    { id: "mean_score", header: "Mean score", value: (p) => p.avg_privacy_score, align: "right", hideBelow: "lg", cell: (p) => num(p.avg_privacy_score == null ? null : Math.round(p.avg_privacy_score)) },
    { id: "scans", header: "Code scans", value: (p) => p.scan_count, align: "right", hideBelow: "xl", cell: (p) => num(p.scan_count) },
    { id: "api", header: "Agent API", value: (p) => p.api_call_count, align: "right", hideBelow: "lg", cell: (p) => num(p.api_call_count) },
    { id: "last", header: "Last activity", value: lastSeen, hideBelow: "sm", cell: (p) => <When at={lastSeen(p)} /> },
  ]

  return (
    <div className="grid min-w-0 gap-4">
      <LoadError error={error} retry={retry} />
      <Section title="Projects" description="Every account's projects, busiest first. A mean score mixes all the scenarios a project ran.">
        <DataTable
          caption="Projects of every account"
          columns={columns}
          rows={rows}
          rowKey={(p) => p.id}
          exportName="projects-usage"
          pageSize={50}
          empty={data.projects.length ? "No project matches." : "No project yet."}
          toolbar={<Filter value={query} onChange={setQuery} label="Project or owner" />}
        />
      </Section>
    </div>
  )
}
