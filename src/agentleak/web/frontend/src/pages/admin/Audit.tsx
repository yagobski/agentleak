// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useMemo, useState } from "react"
import { api, type AuditLogEntry } from "@/lib/api"
import { DataTable, type Column } from "@/components/DataTable"
import { Section } from "@/components/Section"
import { formatStamp } from "@/features/RunsTable"
import { describeAction, Filter, LoadError, Skeleton, useLoad, type TabProps } from "./shared"

const columns: Column<AuditLogEntry>[] = [
  { id: "when", header: "When", value: (e) => e.created_at, cell: (e) => <span className="whitespace-nowrap text-[13px] text-muted-foreground tnum">{formatStamp(e.created_at)}</span> },
  {
    id: "action",
    header: "Action",
    value: (e) => e.action,
    cell: (e) => {
      const { title, detail } = describeAction(e)
      return (
        <span className="block max-w-[26rem]">
          <span className="block font-medium">{title}</span>
          {detail && <span className="block break-words text-[13px] text-muted-foreground">{detail}</span>}
          <span className="block break-all text-[13px] text-muted-foreground sm:hidden">{e.target_email}</span>
        </span>
      )
    },
  },
  { id: "target", header: "Account", value: (e) => e.target_email || e.target_id, hideBelow: "sm", cell: (e) => <span className="break-all text-[13px]">{e.target_email || e.target_id || "–"}</span> },
  { id: "actor", header: "By", value: (e) => e.actor_email, hideBelow: "md", cell: (e) => <span className="break-all text-[13px]">{e.actor_email}</span> },
  { id: "detail", header: "Detail", value: (e) => e.detail, exportOnly: true },
]

export function Audit({ version }: TabProps) {
  const { data, error, retry } = useLoad(api.adminAuditLog, `${version}`)
  const [query, setQuery] = useState("")
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (data ?? []).filter((e) => `${e.action} ${describeAction(e).title} ${e.actor_email} ${e.target_email} ${e.detail}`.toLowerCase().includes(q))
  }, [data, query])
  if (!data) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />
  return (
    <div className="grid min-w-0 gap-4">
      <LoadError error={error} retry={retry} />
      <Section title="Audit log" description="Every change an admin made. Entries cannot be edited or removed here.">
        <DataTable
          caption="Audit log"
          columns={columns}
          rows={rows}
          rowKey={(e) => e.id}
          initialSort={{ id: "when", dir: "desc" }}
          exportName="admin-audit-log"
          pageSize={50}
          empty={data.length ? "No entry matches." : "No admin action recorded yet."}
          toolbar={<Filter value={query} onChange={setQuery} label="Action or account" />}
        />
      </Section>
    </div>
  )
}
