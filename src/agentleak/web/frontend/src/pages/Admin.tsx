// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useCallback, useState } from "react"
import { useSearchParams } from "react-router-dom"
import { RefreshCw } from "lucide-react"
import { adminPages, useMeta } from "@/lib/meta"
import { Button } from "@/components/ui/button"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { PageHeader } from "@/layout/AppShell"
import { Accounts } from "./admin/Accounts"
import { AccountSheet } from "./admin/AccountSheet"
import { useAccountActions } from "./admin/actions"
import { Audit } from "./admin/Audit"
import { Overview } from "./admin/Overview"
import { Projects } from "./admin/Projects"
import { Runs } from "./admin/Runs"
import { Engines } from "./admin/Engines"
import { System } from "./admin/System"
import { ExtensionPage } from "./ExtensionPage"

const TABS = [
  ["overview", "Overview"],
  ["accounts", "Accounts"],
  ["projects", "Projects"],
  ["runs", "Runs"],
  ["engines", "Detection engines"],
] as const
const LAST = [
  ["audit", "Audit log"],
  ["system", "System"],
] as const

/** The admin console. The tab and the open account are in the URL, so both can be linked to. */
export function Admin() {
  const [params, setParams] = useSearchParams()
  const meta = useMeta()
  const extra = adminPages(meta)
  const [version, setVersion] = useState(0)
  const refresh = useCallback(() => setVersion((v) => v + 1), [])
  const wanted = params.get("tab") ?? "overview"
  const known = [...TABS, ...LAST].some(([id]) => id === wanted) || extra.some((p) => p.path.slice(1) === wanted)
  // Until the server says which tabs an extension adds, an unknown one may be
  // one of them: show none rather than load the overview for nothing.
  const tab = known ? wanted : meta ? "overview" : ""

  const openTab = (id: string) => setParams(id === "overview" ? {} : { tab: id })
  const setAccount = (uid: string | null) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev)
      if (uid) next.set("account", uid)
      else next.delete("account")
      return next
    })

  const { ask, dialog } = useAccountActions((user, action) => {
    if (action === "delete" && params.get("account") === user.id) setAccount(null)
    refresh()
  })
  const shared = { version, openAccount: setAccount }

  return (
    <div className="min-w-0">
      <PageHeader
        title="Administration"
        description="Accounts, usage and the server. Reports and traces stay in each account's workspace."
        actions={
          <Button variant="outline" size="sm" onClick={refresh}>
            <RefreshCw /> Refresh
          </Button>
        }
      />
      <Tabs activationMode="manual" value={tab} onValueChange={openTab}>
        <TabsList aria-label="Administration sections">
          {TABS.map(([id, label]) => <TabsTrigger key={id} value={id}>{label}</TabsTrigger>)}
          {extra.map((p) => <TabsTrigger key={p.path} value={p.path.slice(1)}>{p.label}</TabsTrigger>)}
          {LAST.map(([id, label]) => <TabsTrigger key={id} value={id}>{label}</TabsTrigger>)}
        </TabsList>
        <TabsContent value="overview"><Overview {...shared} openRuns={() => openTab("runs")} /></TabsContent>
        <TabsContent value="accounts"><Accounts {...shared} ask={ask} /></TabsContent>
        <TabsContent value="projects"><Projects {...shared} /></TabsContent>
        <TabsContent value="runs"><Runs {...shared} /></TabsContent>
        {extra.map((p) => (
          <TabsContent key={p.path} value={p.path.slice(1)}><ExtensionPage key={version} page={p} embedded /></TabsContent>
        ))}
        <TabsContent value="engines"><Engines {...shared} /></TabsContent>
        <TabsContent value="audit"><Audit {...shared} /></TabsContent>
        <TabsContent value="system"><System {...shared} /></TabsContent>
      </Tabs>
      <AccountSheet uid={params.get("account")} onClose={() => setAccount(null)} version={version} ask={ask} />
      {dialog}
    </div>
  )
}
