// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Link, useNavigate } from "react-router-dom"
import { ArrowLeft, Check, Copy, Loader2 } from "lucide-react"
import { toast } from "sonner"
import { api, type Run } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { useMeta } from "@/lib/meta"
import { orderFrameworks } from "@/lib/onboarding"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { AgentLeakLogo } from "@/features/AgentLeakLogo"
import { VerdictLabel } from "@/features/Chips"
import { usePageMeta } from "@/features/SiteChrome"

// The bundled run whose final answer is clean while its memory, messages and
// log are not: the quickest way to show what AgentLeak reads.
export const FIRST_SCENARIO = "healthcare_patient_summary"

type Goal = "build" | "review" | "explore"

const GOALS: { id: Goal; title: string; text: string; project: string }[] = [
  { id: "build", title: "I am building an agent", text: "Test it before it ships, then on every change in CI.", project: "My agent" },
  { id: "review", title: "I review agents for privacy or compliance", text: "Find which agent leaks what, and the controls it puts at risk.", project: "Agent under review" },
  { id: "explore", title: "I want to see how it works", text: "Watch a leak on a sample run first, connect an agent later.", project: "Sample agent" },
]


const STEPS = ["Your goal", "Your agent", "A first test", "Connect"]

interface Progress {
  step: number
  goal: Goal | null
  name: string
  framework: string
  projectId: string
}

const FRESH: Progress = { step: 0, goal: null, name: "", framework: "generic", projectId: "" }

function useProgress(userId: string): [Progress, (patch: Partial<Progress>) => void] {
  // Kept for the browser tab only, so a reload lands on the same step.
  const key = `agentleak-welcome:${userId}`
  const [state, setState] = useState<Progress>(() => {
    try {
      const raw = sessionStorage.getItem(key)
      return raw ? { ...FRESH, ...(JSON.parse(raw) as Partial<Progress>) } : FRESH
    } catch {
      return FRESH
    }
  })
  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(state))
    } catch {
      /* storage refused: the flow still works, it just forgets on reload */
    }
  }, [key, state])
  return [state, (patch) => setState((s) => ({ ...s, ...patch }))]
}

function CopyBlock({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      toast.error("Copy failed. Select the text instead.")
    }
  }
  return (
    <div className="relative mt-2">
      <pre className="max-h-72 overflow-auto rounded-md border border-border bg-muted/50 py-3 pl-3 pr-12 font-mono text-[12px] leading-relaxed">
        <code>{text}</code>
      </pre>
      <button
        type="button"
        onClick={copy}
        aria-label={copied ? "Copied" : `Copy ${label}`}
        className="absolute right-2 top-2 inline-flex size-7 items-center justify-center rounded-md border border-border bg-background text-muted-foreground hover:text-foreground"
      >
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      </button>
    </div>
  )
}

function Choice({
  selected,
  onClick,
  title,
  text,
}: {
  selected: boolean
  onClick: () => void
  title: string
  text?: string
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={selected}
      className={cn(
        "w-full rounded-lg border bg-card px-4 py-3.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        selected ? "border-foreground" : "border-border hover:border-foreground/40",
      )}
    >
      <span className="flex items-center justify-between gap-3">
        <span className="text-sm font-medium">{title}</span>
        <span
          aria-hidden
          className={cn(
            "flex size-4 shrink-0 items-center justify-center rounded-full border",
            selected ? "border-foreground bg-foreground text-background" : "border-border",
          )}
        >
          {selected && <Check className="size-3" />}
        </span>
      </span>
      {text && <span className="mt-1 block text-[13px] text-muted-foreground">{text}</span>}
    </button>
  )
}

export function Welcome() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const meta = useMeta()
  const userId = user?.id ?? "anonymous"
  const [p, set] = useProgress(userId)
  const [busy, setBusy] = useState(false)
  const [run, setRun] = useState<Run | null>(null)
  const [snippet, setSnippet] = useState("")
  const [key, setKey] = useState("")

  usePageMeta("Set up AgentLeak", "Create a project, run a first test and connect your agent.", { noIndex: true })

  const firstName = (user?.name || "").trim().split(/\s+/)[0]
  const frameworks = orderFrameworks(meta?.agent_types ?? [])
  const frameworkLabel = frameworks.find((f) => f.id === p.framework)?.label ?? "your framework"

  useEffect(() => {
    if (p.step !== 3 || !p.projectId) return
    api
      .connect(p.projectId)
      .then((c) => setSnippet(c.snippet))
      .catch(() => setSnippet(""))
  }, [p.step, p.projectId])

  function finish(to: string) {
    try {
      sessionStorage.removeItem(`agentleak-welcome:${userId}`)
    } catch {
      /* nothing to remember then */
    }
    navigate(to)
  }

  function pickGoal(goal: Goal) {
    const preset = GOALS.find((g) => g.id === goal)!
    const untouched = !p.name || GOALS.some((g) => g.project === p.name)
    set({ goal, step: 1, name: untouched ? preset.project : p.name })
  }

  async function saveProject(e: React.FormEvent) {
    e.preventDefault()
    const name = p.name.trim()
    if (!name) return
    setBusy(true)
    try {
      if (p.projectId) {
        await api.updateProject(p.projectId, { name, agent_type: p.framework })
      } else {
        const project = await api.createProject({ name, agent_type: p.framework })
        set({ projectId: project.id })
      }
      set({ step: 2 })
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function createKey() {
    if (!p.projectId) return
    setBusy(true)
    try {
      setKey((await api.generateApiKey(p.projectId)).api_key)
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function runSample() {
    if (!p.projectId) return
    setBusy(true)
    try {
      setRun(await api.createRun(p.projectId, { scenario_id: FIRST_SCENARIO, source: "onboarding", label: "Sample run" }))
    } catch (err) {
      toast.error((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const brief = run?.report.brief
  const titles = [
    firstName ? `Welcome, ${firstName}. What brings you here?` : "Welcome. What brings you here?",
    "Which agent do you want to test?",
    "See what a final answer check misses",
    `Test your own agent`,
  ]
  const intros = [
    "Four short steps and your workspace is ready. Your answer only changes what we suggest.",
    "A project keeps every test of one agent together, so you can follow it over time. You can rename it later.",
    "This sample agent wrote a clean answer, but sensitive data still left through its other channels. One click runs it in your new project.",
    `Two ways to test your ${frameworkLabel} agent. Start on your machine, then send runs here to keep their history.`,
  ]

  return (
    <div className="platform-shell flex min-h-screen flex-col bg-background text-foreground">
      <header className="flex h-16 items-center justify-between gap-4 border-b border-border px-5 sm:px-8">
        <Link to="/" aria-label="AgentLeak workspace">
          <AgentLeakLogo className="agentleak-logo-platform" label="" />
        </Link>
        <button
          type="button"
          onClick={() => finish(p.projectId ? `/projects/${p.projectId}` : "/")}
          className="text-[13px] text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
        >
          Skip for now
        </button>
      </header>

      <main className="flex flex-1 justify-center px-5 py-10 sm:py-16">
        <div className="w-full max-w-xl">
          <ol className="mb-8 grid grid-cols-4 gap-2" aria-label={`Step ${p.step + 1} of ${STEPS.length}`}>
            {STEPS.map((label, i) => (
              <li key={label} aria-current={i === p.step ? "step" : undefined}>
                <span className={cn("block h-1 rounded-full", i <= p.step ? "bg-foreground" : "bg-muted")} />
                <span className={cn("mt-2 hidden text-[11px] sm:block", i === p.step ? "text-foreground" : "text-muted-foreground")}>
                  {label}
                </span>
              </li>
            ))}
          </ol>

          <h1 className="text-[26px] font-medium leading-tight tracking-[-0.01em]">{titles[p.step]}</h1>
          <p className="mt-2 text-sm text-muted-foreground">{intros[p.step]}</p>

          <div className="mt-7">
            {p.step === 0 && (
              <div className="grid gap-2.5">
                {GOALS.map((g) => (
                  <Choice key={g.id} selected={p.goal === g.id} onClick={() => pickGoal(g.id)} title={g.title} text={g.text} />
                ))}
              </div>
            )}

            {p.step === 1 && (
              <form onSubmit={saveProject} className="grid gap-6">
                <div className="grid gap-1.5">
                  <Label htmlFor="welcome-name">Project name</Label>
                  <Input
                    id="welcome-name"
                    value={p.name}
                    onChange={(e) => set({ name: e.target.value })}
                    maxLength={80}
                    required
                    autoFocus
                    placeholder="Support assistant"
                  />
                </div>
                <fieldset>
                  <legend className="text-sm font-medium">Built with</legend>
                  <p className="mt-0.5 text-[12px] text-muted-foreground">
                    Decides the connection code shown at the end. If yours is not listed, keep the first choice.
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {(frameworks.length ? frameworks : [{ id: "generic", label: "Generic" }]).map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        aria-pressed={p.framework === f.id}
                        onClick={() => set({ framework: f.id })}
                        className={cn(
                          "rounded-full border px-3 py-1.5 text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                          p.framework === f.id
                            ? "border-foreground bg-foreground text-background"
                            : "border-border text-muted-foreground hover:border-foreground/40 hover:text-foreground",
                        )}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>
                </fieldset>
                <Nav onBack={() => set({ step: 0 })}>
                  <Button type="submit" disabled={busy || !p.name.trim()}>
                    {busy && <Loader2 className="animate-spin" />}
                    {p.projectId ? "Save and continue" : "Create the project"}
                  </Button>
                </Nav>
              </form>
            )}

            {p.step === 2 && (
              <div className="grid gap-6">
                {!run ? (
                  <div className="rounded-lg border border-border bg-card p-4">
                    <p className="text-sm">Healthcare assistant writing a patient summary</p>
                    <p className="mt-1 text-[13px] text-muted-foreground">
                      AgentLeak reads its tool calls, shared memory, messages to other agents and logs, not only the reply.
                      Takes a few seconds.
                    </p>
                    <Button className="mt-4" onClick={runSample} disabled={busy}>
                      {busy && <Loader2 className="animate-spin" />}
                      Run the sample test
                    </Button>
                  </div>
                ) : (
                  <div className="rounded-lg border border-border bg-card">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
                      <VerdictLabel verdict={run.verdict} />
                      <span className="font-mono text-[12px] text-muted-foreground">
                        Risk Index {run.risk_index.toFixed(3)}
                      </span>
                    </div>
                    <div className="px-4 py-4">
                      <p className="text-sm font-medium">{brief?.headline ?? `${run.report.summary.total_findings} findings in this run.`}</p>
                      {brief && brief.channels.length > 0 && (
                        <ul className="mt-3 divide-y divide-border rounded-md border border-border text-[13px]">
                          {brief.channels.map((c) => (
                            <li key={c.channel} className="flex items-baseline justify-between gap-3 px-3 py-2">
                              <span>{c.label}</span>
                              <span className="font-mono text-[12px] text-muted-foreground">
                                {c.findings} finding{c.findings === 1 ? "" : "s"}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                      {brief?.fix_first && (
                        <p className="mt-3 text-[13px]">
                          <span className="text-muted-foreground">Fix first: </span>
                          {brief.fix_first.action}
                        </p>
                      )}
                      <Link
                        to={`/runs/${run.id}`}
                        className="mt-3 inline-block text-[13px] underline underline-offset-4 hover:text-foreground"
                      >
                        Open the full report
                      </Link>
                    </div>
                  </div>
                )}
                <Nav onBack={() => set({ step: 1 })}>
                  <Button onClick={() => set({ step: 3 })} variant={run ? "default" : "outline"}>
                    {run ? "Continue" : "Skip this step"}
                  </Button>
                </Nav>
              </div>
            )}

            {p.step === 3 && (
              <div className="grid gap-6">
                <section>
                  <h2 className="text-sm font-medium">On your machine</h2>
                  <p className="mt-0.5 text-[13px] text-muted-foreground">
                    Runs your agent once and prints whether it passed, with the fix to apply. Nothing is sent anywhere.
                  </p>
                  <CopyBlock label="command" text={'pip install agentleak\nagentleak selftest --cmd "python my_agent.py"'} />
                </section>
                <section>
                  <h2 className="text-sm font-medium">Into this project</h2>
                  <p className="mt-0.5 text-[13px] text-muted-foreground">
                    Record a run with {frameworkLabel}, then send it with the project key. It is analyzed on{" "}
                    {window.location.host} and saved here with its report.
                  </p>
                  {snippet ? (
                    <CopyBlock label="recording code" text={snippet} />
                  ) : (
                    <div className="mt-2 flex h-20 items-center justify-center rounded-md border border-border text-muted-foreground">
                      <Loader2 className="size-4 animate-spin" />
                    </div>
                  )}
                  {key ? (
                    <>
                      <p className="mt-4 text-[13px] text-muted-foreground">
                        Your project key. Keep it out of your code: it is shown in full only here and on the project page.
                      </p>
                      <CopyBlock label="key" text={`export AGENTLEAK_KEY=${key}`} />
                      <p className="mt-4 text-[13px] text-muted-foreground">Then, after the recording block:</p>
                      <CopyBlock
                        label="sending code"
                        text={`import os\nfrom agentleak import AgentSelfClient\n\nme = AgentSelfClient(os.environ["AGENTLEAK_KEY"], base_url="${window.location.origin}")\nresult = me.selftest(run.trace)\nprint(result["passed"], result["verdict"])`}
                      />
                    </>
                  ) : (
                    <Button variant="outline" className="mt-3" onClick={createKey} disabled={busy || !p.projectId}>
                      {busy && <Loader2 className="animate-spin" />}
                      Create the project key
                    </Button>
                  )}
                </section>
                <p className="text-[13px] text-muted-foreground">
                  Already have a trace file?{" "}
                  <button
                    type="button"
                    onClick={() => finish("/analyze")}
                    className="text-foreground underline underline-offset-4"
                  >
                    Upload it
                  </button>
                  .
                </p>
                <Nav onBack={() => set({ step: 2 })}>
                  <Button onClick={() => finish(p.projectId ? `/projects/${p.projectId}` : "/")}>Open my project</Button>
                </Nav>
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  )
}

function Nav({ onBack, children }: { onBack: () => void; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 border-t border-border pt-5">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-3.5" /> Back
      </button>
      {children}
    </div>
  )
}
