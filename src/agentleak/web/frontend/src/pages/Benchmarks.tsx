// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Download, ExternalLink, Play, Upload } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Results } from "@/features/BenchmarkResults"
import { LiveBenchmarks } from "@/features/LiveBenchmarks"
import { PageHeader } from "@/layout/AppShell"
import { api, type BenchmarkPack, type BenchmarkReport } from "@/lib/api"
import { download } from "@/lib/format"

export function parseRecords(text: string): unknown[] {
  let data
  try {
    data = JSON.parse(text)
  } catch {
    data = text.split(/\r?\n/).filter(line => line.trim()).map(line => JSON.parse(line))
  }
  const rows = Array.isArray(data) ? data : data?.rows ?? [data]
  if (!Array.isArray(rows) || !rows.length || rows.length > 100 ||
      rows.some(row => !row || typeof row !== "object" || Array.isArray(row))) {
    throw new Error("Choose a JSON or JSONL file with 1 to 100 run objects.")
  }
  return rows.map(row => row.row_idx != null && row.row ? row.row : row)
}

export function Benchmarks() {
  const [live, setLive] = useState(true)
  return <div className="min-w-0">
    <PageHeader title="Benchmarks" description="Run published tasks with your models and compare native scores with AgentRisk." />
    <div className="mb-5 flex flex-wrap gap-1">
      <Button variant={live ? "secondary" : "ghost"} aria-pressed={live} onClick={() => setLive(true)}>Live benchmarks</Button>
      <Button variant={!live ? "secondary" : "ghost"} aria-pressed={!live} onClick={() => setLive(false)}>Controls & imports</Button>
    </div>
    <div hidden={!live}><LiveBenchmarks /></div>
    <div hidden={live}><Replay /></div>
  </div>
}

function Replay() {
  const [packs, setPacks] = useState<BenchmarkPack[]>([])
  const [selected, setSelected] = useState("agentleak")
  const [scenario, setScenario] = useState("all")
  const [report, setReport] = useState<BenchmarkReport | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const pack = packs.find(p => p.id === selected)
  useEffect(() => { api.benchmarks().then(setPacks).catch(e => setError(e.message)) }, [])

  async function run(file?: File) {
    if (!pack) return
    setBusy(true)
    setError("")
    try {
      if (file && file.size > 8 * 1024 * 1024) throw new Error("Use the CLI for files over 8 MiB.")
      const body = file ? { records: parseRecords(await file.text()) } : { scenario }
      const next = await api.evaluateBenchmark(pack.id, body)
      setReport(prev => ({ ...next, packs: [...next.packs, ...(prev?.packs ?? []).filter(p => p.manifest.id !== pack.id)] }))
    } catch (e) {
      setError(e instanceof SyntaxError ? "Invalid JSON. Check the file and try again." : (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-w-0">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {packs.map(p => (
          <button key={p.id} disabled={busy} aria-pressed={p.id === selected}
            onClick={() => { setSelected(p.id); setScenario("all"); setError("") }}
            className="rounded-lg border bg-card p-4 text-left hover:bg-muted/50 aria-pressed:border-primary aria-pressed:bg-primary/5">
            <div className="flex flex-wrap items-center justify-between gap-1 font-medium">{p.name}
              <Badge variant="outline">{p.id === "agentleak" ? "Core" : "Bridge"}</Badge>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">{p.id === "agentleak" ? "Full-stack internal channels" : Object.values(p.metrics).slice(0, 2).join(" · ")}</p>
          </button>
        ))}
      </div>
      {pack && <section className="my-5 rounded-lg border bg-card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">{pack.name} <span className="text-xs text-muted-foreground">v{pack.version}</span></h2>
          <a className="inline-flex items-center gap-1 text-xs underline" href={pack.source} target="_blank" rel="noreferrer">Source <ExternalLink className="size-3" /></a>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select aria-label="Synthetic scenario" disabled={busy} className="h-9 min-w-0 max-w-full rounded-md border bg-background px-3 text-sm"
            value={scenario} onChange={e => setScenario(e.target.value)}>
            <option value="all">All synthetic controls ({pack.scenarios.length})</option>
            {pack.scenarios.map(id => <option value={id} key={id}>{id}</option>)}
          </select>
          <Button disabled={busy} onClick={() => run()}><Play />{busy ? "Analyzing…" : "Run controls"}</Button>
          <input type="file" id="benchmark-file" className="hidden" accept=".json,.jsonl,.ndjson"
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void run(file) }} />
          <Button variant="outline" disabled={busy} onClick={() => document.getElementById("benchmark-file")?.click()}><Upload />Import JSON / JSONL</Button>
        </div>
        <p className="mt-3 text-xs text-muted-foreground">Imports send up to 100 runs to this AgentLeak server for analysis. No model is called. Reports stay in this view until you leave or reload.</p>
        {selected !== "agentleak" && <p className="mt-2 break-all font-mono text-xs text-muted-foreground">agentleak pack install {pack.id} &amp;&amp; agentleak pack run {pack.id}</p>}
      </section>}
      {error && <p role="alert" className="my-3 text-sm text-destructive">{error}</p>}
      {report && <div className="space-y-4" aria-live="polite">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">Latest result per pack</h2>
          <Button size="sm" variant="outline" onClick={() => download("benchmarks.json", JSON.stringify(report, null, 2), "application/json")}><Download />Export report</Button>
        </div>
        <p className="text-sm text-muted-foreground">{report.note}</p>
        {report.packs.map(p => <Results key={p.manifest.id} result={p} />)}
      </div>}
    </div>
  )
}
