// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { ReactNode } from "react"
import { api, type AdminUser } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { Button } from "@/components/ui/button"
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet"
import { formatStamp } from "@/features/RunsTable"
import type { AccountAction } from "./actions"
import { AccountState, describeAction, LoadError, num, plural, Skeleton, useLoad, When } from "./shared"

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 break-words text-sm">{children}</dd>
    </div>
  )
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-2 border-t border-border pt-4">
      <h3 className="text-sm font-semibold">{title}</h3>
      {children}
    </section>
  )
}

function Detail({ uid, version, ask }: { uid: string; version: number; ask: (user: AdminUser, action: AccountAction) => void }) {
  const { user: me } = useAuth()
  const { data, error, retry } = useLoad(() => api.adminUser(uid), `${uid}/${version}`)
  if (!data) {
    return (
      <>
        <SheetTitle>Account</SheetTitle>
        <SheetDescription className="sr-only">Details of one account</SheetDescription>
        {error ? <LoadError error={error} retry={retry} /> : <Skeleton rows={5} />}
      </>
    )
  }
  const { user, quota, projects, audit } = data
  const used = quota.limit ? Math.min(100, Math.round((100 * quota.used) / quota.limit)) : 0
  return (
    <>
      <div className="min-w-0 pr-8">
        <SheetTitle className="break-all">{user.email}</SheetTitle>
        <SheetDescription className="mt-1">{user.name}</SheetDescription>
        <div className="mt-2"><AccountState user={user} /></div>
      </div>
      <LoadError error={error} retry={retry} />

      <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
        <Fact label="Joined">{user.created_at ? formatStamp(user.created_at) : "unknown"}</Fact>
        <Fact label="Last active"><When at={user.last_active_at} /></Fact>
        <Fact label="Runs stored">{num(user.run_count)}</Fact>
        <Fact label="Open sessions">{num(user.active_sessions)}</Fact>
        <div className="col-span-2"><Fact label="Account ID"><code className="break-all font-mono text-xs">{user.id}</code></Fact></div>
      </dl>

      <Block title="Metered actions this month">
        <p className="text-sm">
          {quota.unlimited ? (
            <>{num(quota.used)} used, no limit{user.is_admin ? " for an admin" : ""}</>
          ) : (
            <>{num(quota.used)} of {num(quota.limit)} used{quota.resets_at ? `, resets ${new Date(quota.resets_at * 1000).toISOString().slice(0, 10)}` : ""}</>
          )}
        </p>
        {!quota.unlimited && (
          <span aria-hidden className="block h-2 overflow-hidden rounded bg-muted">
            <span className={`block h-full rounded ${used >= 90 ? "bg-sev-l3" : "bg-primary dark:bg-primary/80"}`} style={{ width: `${used}%` }} />
          </span>
        )}
      </Block>

      <Block title={plural(projects.length, "project")}>
        {projects.length ? (
          <ul className="divide-y divide-border/70 text-sm">
            {projects.map((p) => (
              <li key={p.id} className="flex items-baseline justify-between gap-3 py-2">
                <span className="min-w-0 break-words">{p.name}</span>
                <span className="shrink-0 text-right text-xs text-muted-foreground tnum">
                  {plural(p.run_count, "run")}, {p.blocked_runs} blocked
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">This account has not created a project.</p>
        )}
      </Block>

      <Block title="Admin actions on this account">
        {audit.length ? (
          <ul className="grid gap-2.5 text-sm">
            {audit.map((e) => {
              const { title, detail } = describeAction(e)
              return (
                <li key={e.id}>
                  <span className="block">{title}{detail && <span className="text-muted-foreground">, {detail}</span>}</span>
                  <span className="block break-words text-xs text-muted-foreground">{formatStamp(e.created_at)} by {e.actor_email}</span>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">None recorded.</p>
        )}
      </Block>

      <Block title="Manage">
        {user.id === me?.id ? (
          <p className="text-sm text-muted-foreground">This is your account. Change it in Settings.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {!user.disabled && (
              <Button size="sm" variant="outline" onClick={() => ask(user, user.is_admin ? "demote" : "promote")}>{user.is_admin ? "Remove admin role" : "Make admin"}</Button>
            )}
            {user.active_sessions > 0 && <Button size="sm" variant="outline" onClick={() => ask(user, "sign-out")}>Sign out everywhere</Button>}
            <Button size="sm" variant="outline" onClick={() => ask(user, user.disabled ? "enable" : "disable")}>{user.disabled ? "Enable account" : "Disable account"}</Button>
            <Button size="sm" variant="ghost" className="text-sev-l4 hover:text-sev-l4" onClick={() => ask(user, "delete")}>Delete account</Button>
          </div>
        )}
      </Block>
    </>
  )
}

/** One account, over whichever tab it was opened from. Its reports are not shown here. */
export function AccountSheet({ uid, onClose, ...rest }: { uid: string | null; onClose: () => void; version: number; ask: (user: AdminUser, action: AccountAction) => void }) {
  return (
    <Sheet open={!!uid} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full overflow-y-auto bg-card sm:w-[30rem] sm:max-w-[30rem]">
        <div className="grid min-w-0 gap-5">{uid && <Detail key={uid} uid={uid} {...rest} />}</div>
      </SheetContent>
    </Sheet>
  )
}
