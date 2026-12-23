// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs"
import { ExternalLink, Github, KeyRound, Loader2, Save, ShieldCheck, Trash2, UserRound } from "lucide-react"
import { toast } from "sonner"
import { api, type Meta } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Separator } from "@/components/ui/separator"
import { ModelSettings } from "@/features/ModelSettings"
import { PageHeader } from "@/layout/AppShell"

export function Settings() {
  const [params, setParams] = useSearchParams()
  const section = params.get("tab") ?? ""
  const [meta, setMeta] = useState<Meta | null>(null)
  useEffect(() => {
    api.meta().then(setMeta).catch(() => {})
  }, [])

  return (
    <div className="max-w-3xl">
      <PageHeader title="Settings" description="Manage your profile, model and workspace preferences." />
      <Tabs activationMode="manual" value={["model", "security", "about"].includes(section) ? section : "profile"}
        onValueChange={tab => setParams({ tab })}>
        <TabsList aria-label="Settings sections">
          <TabsTrigger value="profile">Profile</TabsTrigger>
          <TabsTrigger value="model">Model</TabsTrigger>
          <TabsTrigger value="security">Security</TabsTrigger>
          <TabsTrigger value="about">About</TabsTrigger>
        </TabsList>
        <TabsContent value="profile"><AccountCard /></TabsContent>
        <TabsContent value="model"><Card className="p-5"><ModelSettings /></Card></TabsContent>
        <TabsContent value="security" className="space-y-4">
          <PasswordCard />
          <DangerZoneCard />
        </TabsContent>
        <TabsContent value="about">
          <Card className="p-5">
            <div className="flex items-center gap-2 text-sm font-medium">
              <ShieldCheck className="size-4 text-sev-ok" /> Where your data goes
            </div>
            <p className="mt-1.5 text-sm text-muted-foreground">
              This workspace sends traces to the AgentLeak server for analysis. Saved reports live on that server.
              Use synthetic data on hosted workspaces. To keep analysis on your device, run the local CLI.
            </p>

            <Separator className="my-4" />

            <dl className="grid grid-cols-2 gap-y-2.5 text-sm">
              <dt className="text-muted-foreground">Version</dt>
              <dd className="font-mono">{meta?.version ?? "—"}</dd>
              <dt className="text-muted-foreground">Scoring</dt>
              <dd>AgentRisk (RI = WSL / ρ_S)</dd>
              <dt className="text-muted-foreground">Detectors</dt>
              <dd className="font-mono text-xs">{meta?.detectors.join(", ")}</dd>
              <dt className="text-muted-foreground">Channels</dt>
              <dd className="font-mono text-xs">{meta?.channels.length} normalized</dd>
            </dl>

            <Separator className="my-4" />

            <div className="flex flex-wrap gap-4 text-sm">
              <a
                href="https://github.com/yagobski/agentleak"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-primary hover:underline"
              >
                <Github className="size-4" /> Source
              </a>
              <a
                href="https://arxiv.org/abs/2602.11510"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-primary hover:underline"
              >
                <ExternalLink className="size-4" /> AgentRisk paper
              </a>
            </div>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  )
}

// ------------------------------------------------------------- Account
function AccountCard() {
  const { user, setUser } = useAuth()
  const [name, setName] = useState(user?.name ?? "")
  const [busy, setBusy] = useState(false)

  useEffect(() => setName(user?.name ?? ""), [user?.name])

  async function save() {
    if (!name.trim()) return toast.error("Name cannot be empty.")
    setBusy(true)
    try {
      setUser(await api.updateMe({ name: name.trim() }))
      toast.success("Profile updated.")
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not update profile.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="p-5">
      <div className="flex items-center gap-2 text-sm font-medium">
        <UserRound className="size-4 text-primary" /> Account
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="email" className="text-xs">Email</Label>
          <Input id="email" value={user?.email ?? ""} disabled className="mt-1 opacity-70" />
        </div>
        <div>
          <Label htmlFor="display-name" className="text-xs">Display name</Label>
          <Input id="display-name" value={name} onChange={(e) => setName(e.target.value)} className="mt-1" />
        </div>
      </div>
      {user?.is_admin && (
        <p className="mt-2 text-xs text-muted-foreground">
          You are an administrator of this deployment —{" "}
          <Link to="/admin" className="text-primary underline underline-offset-2">open the console</Link>.
        </p>
      )}
      <Button size="sm" className="mt-3" onClick={save} disabled={busy || name.trim() === (user?.name ?? "")}>
        {busy ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <Save className="mr-1.5 size-3.5" />}
        Save
      </Button>
    </Card>
  )
}

// ------------------------------------------------------------ Password
function PasswordCard() {
  const [current, setCurrent] = useState("")
  const [next, setNext] = useState("")
  const [busy, setBusy] = useState(false)

  async function submit() {
    if (next.length < 8) return toast.error("New password must be at least 8 characters.")
    setBusy(true)
    try {
      await api.changePassword({ current_password: current, new_password: next })
      toast.success("Password changed — please sign in again.")
      window.location.href = "/app/login"
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not change password.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="p-5">
      <div className="flex items-center gap-2 text-sm font-medium">
        <KeyRound className="size-4 text-primary" /> Password
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="current-password" className="text-xs">Current password</Label>
          <Input id="current-password" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} className="mt-1" />
        </div>
        <div>
          <Label htmlFor="new-password" className="text-xs">New password</Label>
          <Input id="new-password" type="password" value={next} onChange={(e) => setNext(e.target.value)} className="mt-1" />
        </div>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        Changing your password signs you out everywhere — you'll need to sign in again.
      </p>
      <Button size="sm" className="mt-3" onClick={submit} disabled={busy || !current || !next}>
        {busy ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <KeyRound className="mr-1.5 size-3.5" />}
        Change password
      </Button>
    </Card>
  )
}

// --------------------------------------------------------- Danger zone
function DangerZoneCard() {
  const { user } = useAuth()
  const [password, setPassword] = useState("")
  const [busy, setBusy] = useState(false)

  async function remove() {
    if (!window.confirm("Delete your account and ALL your projects/runs? This cannot be undone.")) return
    setBusy(true)
    try {
      await api.deleteAccount({ password })
      window.location.href = "/app/login"
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Could not delete account.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="border-sev-l4/30 p-5">
      <div className="flex items-center gap-2 text-sm font-medium text-sev-l4">
        <Trash2 className="size-4" /> Danger zone
      </div>
      <p className="mt-1.5 text-sm text-muted-foreground">
        Permanently delete your account and every project, run, and code scan it owns.
        {user?.is_admin && " The last admin of a deployment cannot delete their own account."}
      </p>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        <div className="min-w-56">
          <Label htmlFor="delete-password" className="text-xs">Confirm with your password</Label>
          <Input id="delete-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1" />
        </div>
        <Button variant="destructive" size="sm" onClick={remove} disabled={busy || !password}>
          {busy ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <Trash2 className="mr-1.5 size-3.5" />}
          Delete my account
        </Button>
      </div>
    </Card>
  )
}

