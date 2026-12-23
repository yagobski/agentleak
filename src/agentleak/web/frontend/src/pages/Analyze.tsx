// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react"
import { Link, useNavigate, useSearchParams } from "react-router-dom"
import { ArrowRight, Check, ChevronRight, ClipboardPaste, Copy, FileUp, FlaskConical, Loader2, Play, Save, Swords, TriangleAlert } from "lucide-react"
import { toast } from "sonner"
import { api, type Project, type Report, type Scenario, type TraceDoc } from "@/lib/api"
import { channelSplit, extensionLinks, useMeta } from "@/lib/meta"
import { CAPTURE_WAYS, SAMPLE_TRACE, coverage, formatLabel, type TraceReading } from "@/lib/traceInput"
import { cn } from "@/lib/utils"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { AnalysisOptions, DEFAULT_OPTIONS, optionsSummary, optionsToPayload, type OptionsState } from "@/features/AnalysisOptions"
import { channelWords } from "@/features/Brief"
import { ResultSkeleton, ResultsView } from "@/features/ResultsView"
import { PageHeader } from "@/layout/AppShell"
import { docsLink } from "@/layout/navigation"

type Mode = "scenario" | "file" | "paste"
type AnalysisInput =
  | { kind: "scenario"; id: string }
  | { kind: "trace"; trace: unknown; label: string }

const SESSION_KEY = "agentleak-analyze-last"

const MODES: { id: Mode; label: string; hint: string; icon: typeof Play }[] = [
  { id: "scenario", label: "Try an example", hint: "A ready-made run, to see what a result looks like.", icon: FlaskConical },
  { id: "file", label: "Upload a recording", hint: "A JSON or JSONL file of one run of your agent.", icon: FileUp },
  { id: "paste", label: "Paste a recording", hint: "Messages, spans or a trace, straight from your logs.", icon: ClipboardPaste },
]

interface Saved {
  report: Report
  label: string
  scenarioId?: string
}

function readSaved(): Saved | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY)
    return raw ? (JSON.parse(raw) as Saved) : null
  } catch {
    return null
  }
}

function scenarioLabel(s: Scenario) {
  return s.name && s.name !== s.id ? s.name : s.id
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`
}

export function Analyze() {
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const meta = useMeta()
  const hosted = extensionLinks(meta, "terms").length > 0
  const emissions = channelSplit(meta).emissions
  const urlScenario = params.get("scenario")
  const [scenarios, setScenarios] = useState<Scenario[]>([])
  const [mode, setMode] = useState<Mode>(params.get("input") === "file" ? "file" : "scenario")
  const [scenarioId, setScenarioId] = useState(urlScenario ?? "")
  const [pasted, setPasted] = useState("")
  const [file, setFile] = useState<{ name: string; reading: TraceReading } | null>(null)
  const [reading, setReading] = useState<TraceReading | null>(null)
  const [options, setOptions] = useState<OptionsState>(DEFAULT_OPTIONS)
  const [showOptions, setShowOptions] = useState(false)
  const [busy, setBusy] = useState(false)
  const [loadingFile, setLoadingFile] = useState(false)
  const [error, setError] = useState("")
  const [dragging, setDragging] = useState(false)
  const [saved] = useState(readSaved)
  const [report, setReport] = useState<Report | null>(saved?.report ?? null)
  const [resultLabel, setResultLabel] = useState(saved?.label ?? "")
  const [trace, setTrace] = useState<TraceDoc | null>(null)
  const [lastInput, setLastInput] = useState<AnalysisInput | null>(saved?.scenarioId ? { kind: "scenario", id: saved.scenarioId } : null)
  const [editing, setEditing] = useState(!saved || mode === "file")
  const [saveOpen, setSaveOpen] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    api
      .scenarios()
      .then((list) => {
        setScenarios(list)
        setScenarioId((cur) => cur || list.find((s) => s.source === "builtin" && s.expected_outcome === "leak")?.id || list[0]?.id || "")
      })
      .catch((e) => setError(`Could not load the examples: ${(e as Error).message}`))
  }, [])

  const run = useCallback(
    async (input: AnalysisInput, read: TraceReading | null = null) => {
      setBusy(true)
      setError("")
      try {
        const extras = optionsToPayload(options)
        let traceDoc: TraceDoc | null = null
        let result: Report
        let label: string
        if (input.kind === "scenario") {
          // Fetch the bundled trace so the explorer can show payloads.
          const t = (await api.example(input.id)) as unknown as TraceDoc
          traceDoc = Array.isArray(t?.events) ? t : null
          result = await api.analyze({ ...extras, scenario_id: input.id })
          label = `example ${input.id}`
        } else {
          const t = input.trace as TraceDoc
          traceDoc = Array.isArray(t?.events) ? t : null
          result = await api.analyze({ ...extras, trace: input.trace })
          label = input.label
        }
        setReport(result)
        setTrace(traceDoc)
        setResultLabel(label)
        setLastInput(input)
        setReading(read)
        setEditing(false)
        // Keep the masked report across a reload. Never the trace, and never a
        // report that carries raw values.
        try {
          if (options.redact)
            sessionStorage.setItem(SESSION_KEY, JSON.stringify({ report: result, label, scenarioId: input.kind === "scenario" ? input.id : undefined }))
          else sessionStorage.removeItem(SESSION_KEY)
        } catch {
          /* storage unavailable: the result simply does not survive a reload */
        }
        setParams(
          (p) => {
            const n = new URLSearchParams()
            if (input.kind === "scenario") n.set("scenario", input.id)
            const tab = p.get("tab")
            if (tab) n.set("tab", tab)
            return n
          },
          { replace: true },
        )
      } catch (e) {
        setError((e as Error).message)
      } finally {
        setBusy(false)
      }
    },
    [options, setParams],
  )

  // ?scenario=… is a permalink to "analyze this bundled scenario with defaults".
  const autoRan = useRef(false)
  useEffect(() => {
    if (autoRan.current || !urlScenario || !scenarios.length) return
    autoRan.current = true
    if (saved?.scenarioId === urlScenario && report) {
      // Same result as before the reload; refetch the trace for the explorer.
      api.example(urlScenario).then((t) => setTrace(t as unknown as TraceDoc)).catch(() => {})
      return
    }
    if (scenarios.some((s) => s.id === urlScenario)) void run({ kind: "scenario", id: urlScenario })
  }, [urlScenario, scenarios, run, saved, report])

  async function submit() {
    if (mode === "scenario") {
      if (scenarioId) void run({ kind: "scenario", id: scenarioId })
      return
    }
    if (mode === "file") {
      if (file) void run({ kind: "trace", trace: file.reading.trace, label: file.name }, file.reading)
      return
    }
    if (!pasted.trim()) return
    // A pasted recording is read first, so any supported format works.
    setBusy(true)
    setError("")
    try {
      const read = await api.readTrace({ text: pasted, name: "pasted recording" })
      await run({ kind: "trace", trace: read.trace, label: "pasted recording" }, read)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  async function takeFile(f?: File) {
    if (!f || loadingFile || busy) return
    setError("")
    setMode("file")
    setFile(null)
    const limit = meta?.analysis_limits?.max_analysis_bytes
    if (limit && f.size > limit) {
      setError("This file exceeds the server limit. Run agentleak selftest --trace FILE locally.")
      return
    }
    setLoadingFile(true)
    try {
      const read = await api.readTrace({ text: await f.text(), name: f.name })
      setFile({ name: f.name, reading: read })
    } catch (e) {
      setFile(null)
      setError(`${f.name}: ${(e as Error).message}`)
    } finally {
      setLoadingFile(false)
      if (fileRef.current) fileRef.current.value = ""
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    void takeFile(e.dataTransfer.files?.[0])
  }

  const selected = scenarios.find((s) => s.id === scenarioId)
  const builtins = scenarios.filter((s) => s.source === "builtin")
  const others = scenarios.filter((s) => s.source !== "builtin")
  const ready = mode === "scenario" ? Boolean(scenarioId) : mode === "file" ? Boolean(file) : Boolean(pasted.trim())
  const input = editing || !report

  return (
    <div className="min-w-0">
      <PageHeader
        title="Test an agent"
        description={
          "Check one recorded run of your agent for leaked personal data and secrets: what it sent to tools, memory, other agents, logs and files, as well as its final answer. " +
          (meta?.local_mode ? "This workspace reads recordings locally." : "Selecting a file uploads it to this server for processing. Only upload data you can share here.")
        }
      />

      {input ? (
        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <section
            aria-label="What to test"
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={cn("min-w-0 rounded-lg border border-border bg-card", dragging && "border-dashed border-foreground/60")}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && ready && !busy && !loadingFile) void submit()
            }}
          >
            <div className="border-b border-border p-4">
              <h2 className="mb-3 text-[13px] font-medium">1. Choose what to test</h2>
              <div className="grid gap-2 sm:grid-cols-3" role="tablist" aria-label="Input type">
                {MODES.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    role="tab"
                    aria-selected={mode === m.id}
                    onClick={() => {
                      setMode(m.id)
                      setError("")
                    }}
                    className={cn(
                      "flex min-w-0 items-start gap-2.5 rounded-md border px-3 py-2.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      mode === m.id ? "border-foreground/70 bg-accent/60" : "border-border hover:border-foreground/30",
                    )}
                  >
                    <m.icon className={cn("mt-0.5 size-4 shrink-0", mode === m.id ? "text-foreground" : "text-muted-foreground")} />
                    <span className="min-w-0">
                      <span className="block text-[13px] font-medium">{m.label}</span>
                      <span className="block text-[12px] text-muted-foreground">{m.hint}</span>
                    </span>
                  </button>
                ))}
              </div>
            </div>

            <div className="p-4">
              {mode === "scenario" && (
                <div className="grid gap-4 md:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
                  <label className="block text-[12px] text-muted-foreground">
                    Example run
                    <select
                      value={scenarioId}
                      onChange={(e) => setScenarioId(e.target.value)}
                      className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm text-foreground"
                    >
                      <optgroup label="Built-in (a leaking run and a clean one for each case)">
                        {builtins.map((s) => (
                          <option key={s.id} value={s.id}>
                            {scenarioLabel(s)} · {s.domain} · {s.expected_outcome === "clean" ? "clean" : s.expected_outcome === "leak" ? "leaks" : "?"}
                          </option>
                        ))}
                      </optgroup>
                      {others.length > 0 && (
                        <optgroup label="Imported and custom">
                          {others.map((s) => (
                            <option key={s.id} value={s.id}>
                              {scenarioLabel(s)} · {s.domain}
                            </option>
                          ))}
                        </optgroup>
                      )}
                    </select>
                    <Link to="/scenarios" className="mt-2 inline-block text-[12px] underline-offset-2 hover:text-foreground hover:underline">
                      Browse all examples
                    </Link>
                  </label>
                  {selected && (
                    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1 text-[13px]">
                      <dt className="text-muted-foreground">The agent's task</dt>
                      <dd>{selected.description || "–"}</dd>
                      <dt className="text-muted-foreground">Data to protect</dt>
                      <dd className="break-words font-mono text-[12px]">{selected.sensitive_data.join(", ") || "–"}</dd>
                      {selected.expected_outcome && (
                        <>
                          <dt className="text-muted-foreground">What to expect</dt>
                          <dd>
                            {selected.expected_outcome === "leak"
                              ? "A leak outside the final answer, where an output filter does not look."
                              : "A clean run: the same task, done without leaking."}
                          </dd>
                        </>
                      )}
                    </dl>
                  )}
                </div>
              )}

              {mode === "file" && (
                <div className="space-y-3">
                  <div className="flex flex-col items-start gap-3 rounded-md border border-dashed border-border p-5 sm:flex-row sm:items-center">
                    <input
                      ref={fileRef}
                      type="file"
                      accept="application/json,.json,.jsonl,.ndjson"
                      className="sr-only"
                      id="trace-file"
                      onChange={(e) => takeFile(e.target.files?.[0])}
                    />
                    <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={loadingFile}>
                      {loadingFile ? <Loader2 className="animate-spin motion-reduce:animate-none" /> : <FileUp />}
                      {file ? "Choose another file" : "Choose a file"}
                    </Button>
                    <p className="min-w-0 text-[13px] text-muted-foreground">
                      {file ? (
                        <span className="break-all font-mono text-foreground">{file.name}</span>
                      ) : (
                        "or drop it on this panel. OpenAI messages, Claude Code transcripts, OpenTelemetry spans and AgentLeak traces are recognised as they are."
                      )}
                    </p>
                  </div>
                  {file && <ReadingSummary reading={file.reading} emissions={emissions} />}
                </div>
              )}

              {mode === "paste" && (
                <div className="space-y-2">
                  <Textarea
                    value={pasted}
                    onChange={(e) => setPasted(e.target.value)}
                    spellCheck={false}
                    aria-label="Recording, as JSON or JSON lines"
                    className="h-56 resize-y font-mono text-[12px]"
                    placeholder={'[\n  {"role": "user", "content": "..."},\n  {"role": "assistant", "tool_calls": [...]},\n  {"role": "tool", "content": "..."}\n]'}
                  />
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground">
                    <span>JSON or JSON lines. The format is recognised when you run the test.</span>
                    <button
                      type="button"
                      onClick={() => setPasted(SAMPLE_TRACE)}
                      className="rounded-sm underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      Insert a sample
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="border-t border-border px-4 py-3">
              <button
                type="button"
                aria-expanded={showOptions}
                onClick={() => setShowOptions((o) => !o)}
                className="inline-flex max-w-full items-start gap-1 rounded-sm text-left text-[12px] text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <ChevronRight className={cn("mt-px size-3.5 shrink-0 transition-transform motion-reduce:transition-none", showOptions && "rotate-90")} />
                <span>
                  2. Options (optional): <span className="text-foreground">{optionsSummary(options)}</span>
                </span>
              </button>
              {showOptions && (
                <div className="mt-4">
                  <AnalysisOptions value={options} onChange={setOptions} />
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3 border-t border-border px-4 py-3">
              <Button onClick={() => void submit()} disabled={!ready || busy || loadingFile}>
                {busy ? <Loader2 className="animate-spin motion-reduce:animate-none" /> : <Play />}
                {busy ? "Testing" : "Run the test"}
              </Button>
              <span className="text-[12px] text-muted-foreground">
                <kbd className="rounded border border-border px-1 font-mono">Ctrl</kbd>+<kbd className="rounded border border-border px-1 font-mono">Enter</kbd> also runs it
              </span>
              {report && (
                <Button variant="ghost" size="sm" className="ml-auto" onClick={() => setEditing(false)}>
                  Back to the last result
                </Button>
              )}
            </div>
            {error && (
              <p role="alert" className="border-t border-border px-4 py-3 text-[13px] text-sev-l4">
                {error}
              </p>
            )}
          </section>

          <CaptureGuide docs={`${docsLink(hosted).to}/integrations`} />
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-card px-4 py-2.5 text-[13px]">
          <span className="text-muted-foreground">Tested</span>
          <span className="min-w-0 break-all font-mono">{resultLabel}</span>
          {reading && (
            <>
              <span className="text-muted-foreground">·</span>
              <span className="text-muted-foreground">
                {formatLabel(reading.format)}, {plural(reading.events, "event")}
              </span>
            </>
          )}
          <span className="text-muted-foreground">·</span>
          <span className="min-w-0 text-muted-foreground">{optionsSummary(options)}</span>
          <span className="rounded border border-border px-1.5 py-0.5 text-[11px] text-muted-foreground">not saved</span>
          <Button variant="outline" size="sm" className="ml-auto" onClick={() => setEditing(true)}>
            Test another run
          </Button>
        </div>
      )}

      <div className="mt-6">
        {busy && <ResultSkeleton />}
        {!busy && report && !input && reading && <CoverageNote reading={reading} emissions={emissions} />}
        {!busy && report && !input && (
          <ResultsView
            report={report}
            trace={trace}
            onTrace={setTrace}
            actions={
              <Button size="sm" onClick={() => setSaveOpen(true)} disabled={!lastInput && !trace}>
                <Save /> Save as run
              </Button>
            }
          />
        )}
        {!busy && report && !input && (
          <NextSteps canSave={Boolean(lastInput || trace)} onSave={() => setSaveOpen(true)} onAnother={() => setEditing(true)} />
        )}
        {!busy && input && <WhatYouGet />}
      </div>

      <SaveDialog
        open={saveOpen}
        onOpenChange={setSaveOpen}
        input={lastInput ?? (trace ? { kind: "trace", trace, label: resultLabel } : null)}
        options={options}
        onSaved={(id) => nav(`/runs/${id}`)}
      />
    </div>
  )
}

/** What the server read in an uploaded recording, before it is scored. */
function ReadingSummary({ reading, emissions }: { reading: TraceReading; emissions: readonly string[] }) {
  const cover = coverage(reading.channels, emissions)
  return (
    <div className="rounded-md border border-border bg-background/40 p-3 text-[13px]">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Check className="size-4 shrink-0 text-sev-ok" aria-hidden />
        <span>
          Read as <span className="font-medium">{formatLabel(reading.format)}</span>: {plural(reading.events, "event")}
          {reading.parties.length > 1 ? `, ${reading.parties.length} parties` : ""}.
        </span>
      </p>
      <ul className="mt-2.5 flex flex-wrap gap-1.5" aria-label="Where this recording lets a leak be found">
        {cover.seen.map((c) => (
          <li key={c.channel} className="rounded border border-border px-1.5 py-0.5 text-[12px]">
            {channelWords(c.channel)} <span className="font-mono text-muted-foreground">{c.events}</span>
          </li>
        ))}
        {cover.unseen.map((c) => (
          <li key={c} className="rounded border border-dashed border-border px-1.5 py-0.5 text-[12px] text-muted-foreground">
            {channelWords(c)} <span className="font-mono">0</span>
          </li>
        ))}
      </ul>
      <CoverageWarning reading={reading} emissions={emissions} />
    </div>
  )
}

function coverageSentence(reading: TraceReading, emissions: readonly string[]): string {
  const cover = coverage(reading.channels, emissions)
  if (!cover.seen.length) return "This recording has no agent output at all, so there is nothing a leak could be found in."
  if (cover.outputOnly)
    return "This recording only has the final answer. Leaks through tools, memory, logs and messages between agents cannot be found in it; record those too for a complete test."
  if (cover.unseen.length) return `Nothing was recorded for ${cover.unseen.map(channelWords).join(", ")}. A leak there would not show in this test.`
  return ""
}

function CoverageWarning({ reading, emissions }: { reading: TraceReading; emissions: readonly string[] }) {
  const sentence = coverageSentence(reading, emissions)
  const lines = [...(sentence ? [sentence] : []), ...reading.notes]
  if (!lines.length) return null
  return (
    <div className="mt-2.5 space-y-1 text-[12px] text-muted-foreground">
      {lines.map((line) => (
        <p key={line} className="flex items-start gap-1.5">
          <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>{line}</span>
        </p>
      ))}
    </div>
  )
}

/** Above a result: what this recording could not show, so a clean verdict is not over-read. */
function CoverageNote({ reading, emissions }: { reading: TraceReading; emissions: readonly string[] }) {
  if (!coverageSentence(reading, emissions) && !reading.notes.length) return null
  return (
    <div className="mb-4 rounded-lg border border-border bg-card px-4 py-1 pb-3">
      <CoverageWarning reading={reading} emissions={emissions} />
    </div>
  )
}

/** How to obtain a recording, for someone who does not have one yet. */
function CaptureGuide({ docs }: { docs: string }) {
  const [way, setWay] = useState(CAPTURE_WAYS[0].id)
  const current = CAPTURE_WAYS.find((w) => w.id === way) ?? CAPTURE_WAYS[0]

  async function copy() {
    try {
      await navigator.clipboard.writeText(current.code)
      toast.success("Copied")
    } catch {
      toast.error("Could not copy; select the text instead")
    }
  }

  return (
    <aside aria-label="How to get a recording" className="min-w-0 rounded-lg border border-border bg-card p-4">
      <h2 className="text-[13px] font-medium">No recording of your agent yet?</h2>
      <p className="mt-1 text-[12px] text-muted-foreground">
        A recording, or trace, is the list of what one run of your agent received and sent. There are three ways to get one.
      </p>
      <div className="mt-3 flex flex-col gap-1" role="tablist" aria-label="Ways to get a recording">
        {CAPTURE_WAYS.map((w) => (
          <button
            key={w.id}
            type="button"
            role="tab"
            aria-selected={w.id === way}
            onClick={() => setWay(w.id)}
            className={cn(
              "rounded-md px-2.5 py-1.5 text-left text-[13px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              w.id === way ? "bg-accent font-medium text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {w.title}
          </button>
        ))}
      </div>
      <p className="mt-3 text-[12px] text-muted-foreground">{current.lead}</p>
      <div className="relative mt-2">
        <pre className="max-h-64 overflow-auto rounded-md border border-border bg-background p-3 pr-10 font-mono text-[11.5px] leading-relaxed">
          <code>{current.code}</code>
        </pre>
        {current.language !== "text" && (
          <button
            type="button"
            onClick={copy}
            aria-label="Copy the code"
            className="absolute right-1.5 top-1.5 rounded-md border border-border bg-card p-1.5 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Copy className="size-3.5" />
          </button>
        )}
      </div>
      <a href={docs} target="_blank" rel="noreferrer" className="mt-3 inline-flex items-center gap-1 text-[12px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline">
        Guides for each framework <ArrowRight className="size-3" />
      </a>
    </aside>
  )
}

function Step({ icon, title, children, action }: { icon: ReactNode; title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <li className="flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-card p-4">
      <div className="flex items-center gap-2 text-[13px] font-medium">
        {icon}
        {title}
      </div>
      <p className="text-[12px] text-muted-foreground">{children}</p>
      {action && <div className="mt-auto pt-1">{action}</div>}
    </li>
  )
}

/** Before the first test: what the result will contain. */
function WhatYouGet() {
  return (
    <section aria-label="What the result contains">
      <h2 className="mb-3 text-[13px] font-medium">What you get</h2>
      <ul className="grid gap-3 md:grid-cols-3">
        <Step icon={<Check className="size-4 text-muted-foreground" />} title="A plain verdict">
          Whether the run leaked, what leaked and where: the final answer, tool calls, memory, messages between agents, logs or files.
        </Step>
        <Step icon={<TriangleAlert className="size-4 text-muted-foreground" />} title="Each leak, located">
          Every finding points to the exact step of the run, with the value masked, its severity and the rule that caught it.
        </Step>
        <Step icon={<ArrowRight className="size-4 text-muted-foreground" />} title="What to fix first">
          The place to fix first, a score you can compare between versions, and whether a release gate would stop this run.
        </Step>
      </ul>
    </section>
  )
}

/** After a result: the three things worth doing with it. */
function NextSteps({ canSave, onSave, onAnother }: { canSave: boolean; onSave: () => void; onAnother: () => void }) {
  return (
    <section aria-label="Next steps" className="mt-8">
      <h2 className="mb-3 text-[13px] font-medium">Next steps</h2>
      <ul className="grid gap-3 md:grid-cols-3">
        <Step
          icon={<Save className="size-4 text-muted-foreground" />}
          title="Keep this result"
          action={
            <Button size="sm" onClick={onSave} disabled={!canSave}>
              Save as run
            </Button>
          }
        >
          Save it in a project to follow the trend, compare two versions of your agent and share the report.
        </Step>
        <Step
          icon={<Play className="size-4 text-muted-foreground" />}
          title="Test after a fix"
          action={
            <Button size="sm" variant="outline" onClick={onAnother}>
              Test another run
            </Button>
          }
        >
          Change the agent, record a new run and test it again. Two saved runs can be compared side by side.
        </Step>
        <Step
          icon={<Swords className="size-4 text-muted-foreground" />}
          title="Try to make it leak"
          action={
            <Button size="sm" variant="outline" asChild>
              <Link to="/playground">Simulate attacks</Link>
            </Button>
          }
        >
          One recorded run shows one behaviour. Known attacks show whether the agent still holds when someone pushes it.
        </Step>
      </ul>
    </section>
  )
}

function SaveDialog({
  open,
  onOpenChange,
  input,
  options,
  onSaved,
}: {
  open: boolean
  onOpenChange: (v: boolean) => void
  input: AnalysisInput | null
  options: OptionsState
  onSaved: (runId: string) => void
}) {
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState("")
  const [newName, setNewName] = useState("")
  const [label, setLabel] = useState("")
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    api
      .projects()
      .then((ps) => {
        setProjects(ps)
        setProjectId((cur) => cur || ps[0]?.id || "new")
        if (!ps.length) setNewName("Ad-hoc analyses")
      })
      .catch((e) => toast.error((e as Error).message))
  }, [open])

  async function save() {
    if (!input) return
    setBusy(true)
    try {
      let pid = projectId
      if (pid === "new") {
        if (!newName.trim()) {
          toast.error("Name the new project")
          return
        }
        pid = (await api.createProject({ name: newName.trim(), agent_type: "generic" })).id
      }
      const extras = optionsToPayload(options)
      const body = {
        detectors: extras.detectors,
        redact: extras.redact,
        vault: extras.vault,
        custom_detectors: extras.custom_detectors,
        source: "analyze",
        label: label.trim(),
        ...(input.kind === "scenario" ? { scenario_id: input.id } : { trace: input.trace }),
      }
      const runResult = await api.createRun(pid, body)
      toast.success(`Saved as ${runResult.id}`)
      onOpenChange(false)
      onSaved(runResult.id)
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Save as run</DialogTitle>
          <DialogDescription>
            The trace is re-scored inside the project and only the report is stored, with values masked unless you turned
            masking off. The project's own detector settings are merged with these options.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <label className="block text-[12px] text-muted-foreground">
            Project
            <select value={projectId} onChange={(e) => setProjectId(e.target.value)} className="mt-1 h-9 w-full rounded-md border border-input bg-background px-2 text-sm text-foreground">
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
              <option value="new">New project…</option>
            </select>
          </label>
          {projectId === "new" && (
            <label className="block text-[12px] text-muted-foreground">
              New project name
              <Input value={newName} onChange={(e) => setNewName(e.target.value)} className="mt-1" />
            </label>
          )}
          <label className="block text-[12px] text-muted-foreground">
            Label (optional)
            <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. before-mitigation" className="mt-1" />
          </label>
          {options.gate && <p className="text-[12px] text-muted-foreground">The evaluation gate is not stored with runs; the saved run uses the engine's blocking rule.</p>}
        </div>
        <div className="mt-2 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button onClick={save} disabled={busy || !input}>
            {busy && <Loader2 className="animate-spin motion-reduce:animate-none" />} Save run
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
