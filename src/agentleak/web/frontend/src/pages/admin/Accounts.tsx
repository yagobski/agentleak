// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useMemo, useState } from "react"
import { MoreHorizontal } from "lucide-react"
import { api, type AdminUser } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { DataTable, type Column } from "@/components/DataTable"
import { Section } from "@/components/Section"
import type { AccountAction } from "./actions"
import { AccountState, Choice, Filter, LoadError, num, plural, Skeleton, useLoad, When, type TabProps } from "./shared"

type Group = "all" | "admins" | "disabled" | "idle"

/** Which accounts a group holds. Idle: signed up, and never stored a run. */
export const inGroup = (u: AdminUser, group: Group): boolean =>
  group === "all" || (group === "admins" ? !!u.is_admin : group === "disabled" ? u.disabled : u.run_count === 0)

export function Accounts({ version, openAccount, ask }: TabProps & { ask: (user: AdminUser, action: AccountAction) => void }) {
  const { user: me } = useAuth()
  const { data, error, retry } = useLoad(api.adminUsers, `${version}`)
  const [query, setQuery] = useState("")
  const [group, setGroup] = useState<Group>("all")

  const count = (g: Group) => (data ?? []).filter((u) => inGroup(u, g)).length
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (data ?? []).filter((u) => inGroup(u, group) && `${u.email} ${u.name} ${u.id}`.toLowerCase().includes(q))
  }, [data, query, group])

  if (!data) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />

  const columns: Column<AdminUser>[] = [
    {
      id: "email",
      header: "Account",
      value: (u) => u.email,
      cell: (u) => (
        <span className="block min-w-0 max-w-[20rem]">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation()
              openAccount(u.id)
            }}
            className="block max-w-full break-all rounded-sm text-left font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {u.email}
          </button>
          <span className="block truncate text-xs text-muted-foreground">
            {u.name}
            {u.id === me?.id && " (you)"}
          </span>
          <span className="mt-1 block sm:hidden">
            <AccountState user={u} /> <span className="text-xs text-muted-foreground">{plural(u.run_count, "run")}</span>
          </span>
        </span>
      ),
    },
    { id: "name", header: "Name", value: (u) => u.name, exportOnly: true },
    { id: "state", header: "Status", hideBelow: "sm", value: (u) => (u.disabled ? "disabled" : u.is_admin ? "admin" : "member"), cell: (u) => <AccountState user={u} /> },
    { id: "projects", header: "Projects", hideBelow: "sm", align: "right", value: (u) => u.project_count, cell: (u) => num(u.project_count) },
    { id: "runs", header: "Runs", hideBelow: "sm", align: "right", value: (u) => u.run_count, cell: (u) => num(u.run_count) },
    { id: "month_actions", header: "This month", hideBelow: "lg", align: "right", value: (u) => u.month_actions, cell: (u) => num(u.month_actions) },
    { id: "last_active", header: "Last active", hideBelow: "md", value: (u) => u.last_active_at, cell: (u) => <When at={u.last_active_at} /> },
    { id: "joined", header: "Joined", hideBelow: "lg", value: (u) => u.created_at ?? null, cell: (u) => <When at={u.created_at} none="unknown" /> },
    {
      id: "actions",
      header: "",
      value: () => "",
      sortable: false,
      exportable: false,
      align: "right",
      cell: (u) => (
        <span onClick={(e) => e.stopPropagation()}>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" className="-my-1 size-9" aria-label={`Actions for ${u.email}`}>
                <MoreHorizontal />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => openAccount(u.id)}>View details</DropdownMenuItem>
              {u.id !== me?.id && (
                <>
                  {!u.disabled && <DropdownMenuItem onSelect={() => ask(u, u.is_admin ? "demote" : "promote")}>{u.is_admin ? "Remove admin role" : "Make admin"}</DropdownMenuItem>}
                  {u.active_sessions > 0 && <DropdownMenuItem onSelect={() => ask(u, "sign-out")}>Sign out everywhere</DropdownMenuItem>}
                  <DropdownMenuItem onSelect={() => ask(u, u.disabled ? "enable" : "disable")}>{u.disabled ? "Enable account" : "Disable account"}</DropdownMenuItem>
                  <DropdownMenuItem destructive onSelect={() => ask(u, "delete")}>Delete account</DropdownMenuItem>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </span>
      ),
    },
  ]

  return (
    <div className="grid min-w-0 gap-4">
      <LoadError error={error} retry={retry} />
      <Section title="Accounts" description="“This month” counts metered actions. “Last active” is the latest sign-in on record, run or metered action.">
        <DataTable
          caption="Accounts"
          columns={columns}
          rows={rows}
          rowKey={(u) => u.id}
          initialSort={{ id: "joined", dir: "desc" }}
          exportName="accounts"
          pageSize={50}
          onRowClick={(u) => openAccount(u.id)}
          empty="No account matches."
          toolbar={
            <>
              <Filter value={query} onChange={setQuery} label="Email, name or ID" />
              <Choice
                label="Show"
                value={group}
                onChange={setGroup}
                options={[
                  { id: "all", label: "All", count: count("all") },
                  { id: "admins", label: "Admins", count: count("admins") },
                  { id: "disabled", label: "Disabled", count: count("disabled") },
                  { id: "idle", label: "No run yet", count: count("idle") },
                ]}
              />
            </>
          }
        />
      </Section>
    </div>
  )
}
