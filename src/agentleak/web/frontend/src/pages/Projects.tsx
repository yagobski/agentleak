// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { Bot, Plus, Search } from "lucide-react"
import { toast } from "sonner"
import { api, type Project } from "@/lib/api"
import { agentLabel } from "@/lib/agents"
import { EngineSelect } from "@/features/EngineSelect"
import { useAgentTypes } from "@/lib/hooks"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { PageHeader } from "@/layout/AppShell"
import { DataTable, type Column } from "@/components/DataTable"
import { VerdictLabel } from "@/features/Chips"
import { formatStamp } from "@/features/RunsTable"
import type { LeaderboardEntry } from "@/lib/api"

export function NewProjectDialog({ onCreated }: { onCreated: (p: Project) => void }) {
  const agentTypes = useAgentTypes()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState("")
  const [agentType, setAgentType] = useState("generic")
  const [prefetch, setPrefetch] = useState(true)
  const [engine, setEngine] = useState("agentleak")
  const [description, setDescription] = useState("")
  const [busy, setBusy] = useState(false)

  async function submit() {
    if (!name.trim()) return toast.error("Project name is required")
    setBusy(true)
    try {
      const p = await api.createProject({ name: name.trim(), agent_type: agentType, description, config: { detection: { engine, prefetch } } })
      toast.success(`Created “${p.name}”`)
      setOpen(false)
      setName("")
      setDescription("")
      setEngine("agentleak")
      setPrefetch(true)
      onCreated(p)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <Plus /> New project
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New project</DialogTitle>
          <DialogDescription>A project groups one agent or system, its privacy policy, traces and test evidence.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="project-name">Name</Label>
            <Input id="project-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="support-bot" autoFocus />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="project-framework">Agent framework</Label>
            <Select value={agentType} onValueChange={setAgentType}>
              <SelectTrigger id="project-framework">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {agentTypes.map((t) => (
                  <SelectItem key={t.id} value={t.id}>
                    {t.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="project-engine">PII detection engine</Label>
            <EngineSelect id="project-engine" value={engine} onChange={setEngine} prefetch={prefetch} onPrefetch={setPrefetch} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="project-purpose">Purpose and privacy boundary <span className="text-muted-foreground">(recommended)</span></Label>
            <Textarea id="project-purpose" value={description} onChange={(e) => setDescription(e.target.value)} className="min-h-[72px]" placeholder="What does this agent do, and which data must it never expose?" />
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="ghost">Cancel</Button>
          </DialogClose>
          <Button onClick={submit} disabled={busy}>
            Create project
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

export function Projects() {
  const [query, setQuery] = useState("")
  const [projects, setProjects] = useState<Project[]>([])
  const [loading, setLoading] = useState(true)
  const nav = useNavigate()
  const [board, setBoard] = useState<Record<string, LeaderboardEntry>>({})
  useEffect(() => {
    api.projects().then(setProjects).catch(() => {}).finally(() => setLoading(false))
    // The project list carries no run statistics; the leaderboard does.
    api.leaderboard().then((r) => setBoard(Object.fromEntries(r.entries.map((e) => [e.project_id, e])))).catch(() => {})
  }, [])

  const latest = (id: string) => board[id]
  const columns: Column<Project>[] = [
    {
      id: "name",
      header: "Project",
      value: (p) => p.name,
      cell: (p) => (
        <div className="max-w-[38vw] sm:max-w-[26rem]">
          <Link to={`/projects/${p.id}`} className="block truncate underline decoration-border underline-offset-2 hover:decoration-foreground" title={p.name} onClick={(e) => e.stopPropagation()}>
            {p.name}
          </Link>
          {p.description && <div className="truncate text-[12px] text-muted-foreground" title={p.description}>{p.description}</div>}
          {p.shared_by && (
            <div className="truncate text-[12px] text-muted-foreground" title={`Shared by ${p.shared_by}`}>
              Shared by {p.shared_by} · {p.access === "read" ? "view only" : "can edit"}
            </div>
          )}
        </div>
      ),
    },
    { id: "framework", header: "Framework", value: (p) => agentLabel(p.agent_type), hideBelow: "sm", cell: (p) => <span className="text-[12px]">{agentLabel(p.agent_type)}</span> },
    { id: "runs", header: "Runs", value: (p) => latest(p.id)?.runs ?? 0, align: "right", cell: (p) => <span className="font-mono text-[12px]">{latest(p.id)?.runs ?? 0}</span> },
    {
      id: "verdict",
      header: "Latest verdict",
      value: (p) => latest(p.id)?.verdict ?? "",
      cell: (p) => (latest(p.id) ? <VerdictLabel verdict={latest(p.id)!.verdict} /> : <span className="text-[12px] text-muted-foreground">no run yet</span>),
    },
    { id: "risk_index", header: "Risk Index", hideBelow: "sm", value: (p) => latest(p.id)?.risk_index ?? null, align: "right", cell: (p) => <span className="font-mono text-[12px]">{latest(p.id)?.risk_index.toFixed(3) ?? "–"}</span> },
    { id: "updated", header: "Updated", value: (p) => p.updated_at, hideBelow: "md", cell: (p) => <span className="font-mono text-[11px] text-muted-foreground">{formatStamp(p.updated_at)}</span> },
  ]

  return (
    <div className="min-w-0">
      <PageHeader
        title="Projects"
        description="Manage agents, connect integrations and track test results."
        actions={projects.length > 0 && <NewProjectDialog onCreated={(p) => nav(`/projects/${p.id}`)} />}
      />

      {loading ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Card key={i} className="h-28 animate-pulse p-4">
              <div className="h-4 w-2/3 rounded bg-muted" />
              <div className="mt-2 h-3 w-full rounded bg-muted/70" />
              <div className="mt-6 h-3 w-1/3 rounded bg-muted/50" />
            </Card>
          ))}
        </div>
      ) : !projects.length ? (
        <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
          <Bot className="size-8 text-muted-foreground" />
          <div>
            <div className="font-medium">No projects yet</div>
            <p className="mt-1 text-sm text-muted-foreground">Create one to connect an agent and track its privacy over time.</p>
          </div>
          <NewProjectDialog onCreated={(p) => nav(`/projects/${p.id}`)} />
        </Card>
      ) : (
        <div className="rounded-lg border border-border bg-card">
          <DataTable
            caption="Projects"
            columns={columns}
            toolbar={
              <div className="relative w-full sm:max-w-xs">
                <Search className="absolute left-3 top-3 size-4 text-muted-foreground" />
                <Input data-shortcut="search" aria-label="Search projects" placeholder="Search projects" value={query}
                  onChange={e => setQuery(e.target.value)} className="pl-9" />
              </div>
            }
            empty="No projects match your search."
            rows={projects.filter(p => [p.name, p.description, agentLabel(p.agent_type)].join(" ").toLowerCase().includes(query.trim().toLowerCase()))}
            rowKey={(p) => p.id}
            initialSort={{ id: "updated", dir: "desc" }}
            exportName="projects"
            onRowClick={(p) => nav(`/projects/${p.id}`)}
          />
        </div>
      )}
    </div>
  )
}
