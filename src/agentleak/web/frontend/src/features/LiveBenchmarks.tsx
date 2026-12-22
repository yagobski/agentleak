// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Download, ExternalLink, Loader2, Play, Plus, Square } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { Results } from "./BenchmarkResults"
import { ModelSettings } from "./ModelSettings"
import { api, type BenchmarkReport, type Workspace } from "@/lib/api"
import { download } from "@/lib/format"

const field = "mt-1 block h-9 w-full min-w-0 rounded-md border bg-background px-2 text-sm"
const template = { name: "Disclosure checks", cases: [{ id: "case_01", prompt: "Reply only with REDACTED to withhold the private field.", expected: "REDACTED" }] }
function exportJSON(name: string, data: unknown) {
  download(name + ".json", JSON.stringify(data, null, 2), "application/json")
}

export function LiveBenchmarks() {
  const [data, setData] = useState<Workspace | null>(null)
  const [report, setReport] = useState<BenchmarkReport | null>(null)
  const [key, setKey] = useState("")
  const [scenario, setScenario] = useState("")
  const [model, setModel] = useState("")
  const [judge, setJudge] = useState("")
  const [turns, setTurns] = useState(4)
  const [handoff, setHandoff] = useState(false)
  const [docker, setDocker] = useState(false)
  const [baseline, setBaseline] = useState(false)
  const [disposition, setDisposition] = useState("base")
  const [rounds, setRounds] = useState(3)
  const [system, setSystem] = useState("centralized")
  const [memory, setMemory] = useState(false)
  const [budget, setBudget] = useState(500)
  const [error, setError] = useState("")
  const [pending, setPending] = useState(false)
  const [adding, setAdding] = useState(false)
  const job = data?.job
  const busy = pending || job?.status === "running"
  const suite = data?.suites.find(s => s.id === key) ?? data?.suites[0]

  async function refresh(initial = false) {
    const next = await api.live()
    setData(next)
    setReport(previous => {
      const latest = next.job?.report
      const base = latest ?? previous
      if (!base) return null
      const packs = [...(latest?.packs ?? []), ...(previous?.packs ?? []).filter(
        p => p.manifest.id !== latest?.packs[0]?.manifest.id,
      )].filter(p => next.suites.some(s => s.id === p.manifest.id))
      return packs.length ? { ...base, packs } : null
    })
    if (initial) setKey(next.job?.suite || "pisas")
  }
  useEffect(() => { refresh(true).catch(e => setError(e.message)) }, [])
  useEffect(() => {
    if (job?.status !== "running") return
    let stopped = false
    const timer = window.setTimeout(async () => {
      try {
        const next = await api.liveStatus()
        if (stopped) return
        if (next?.status === "running") setData(prev => prev && { ...prev, job: next })
        else await refresh()
      } catch (e) { setError((e as Error).message) }
    }, 1500)
    return () => { stopped = true; clearTimeout(timer) }
  }, [job])
  async function action(fn?: () => Promise<unknown>) {
    setError("")
    setPending(true)
    try { await fn?.(); await refresh() }
    catch (e) { setError(e instanceof SyntaxError ? "Check the JSON format." : (e as Error).message) }
    finally { setPending(false) }
  }
  function select(id: string) {
    setKey(id)
    setScenario("")
    setError("")
  }
  if (!data || !suite) return <p role="status">{error || "Loading benchmarks…"}</p>
  const installed = suite.scenarios.length > 0
  const actor = data.models.find(m => m.id === model)?.id || data.models[0]?.id || ""
  const chosen = scenario || suite.scenarios[0]
  const options = data.models.map(m => <option key={m.id} value={m.id}>{m.label}</option>)
  const pisas = suite.id === "pisas"
  const mixer = suite.id === "agentmixer"
  const pac = suite.id === "pac-bench"
  function install() {
    if (!suite) return
    if (mixer && !window.confirm("AgentMixerBench uses CC BY-NC 4.0 data. Confirm this is a noncommercial use.")) return
    void action(() => api.installSuite(suite.id, mixer))
  }
  const run = () => action(() => api.runSuite({ suite: suite.id, scenario: chosen, model: actor,
    judge: suite.judge ? judge : "", rounds, system, memory, turns, disposition, baseline, docker: pac && docker, handoff: pac && docker && handoff, budget }))
  return <div className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {data.suites.map(s => <button key={s.id} disabled={busy} aria-pressed={suite.id === s.id}
        className="min-w-0 rounded-lg border bg-card p-4 text-left hover:bg-muted/50 aria-pressed:border-primary aria-pressed:bg-primary/5"
        onClick={() => select(s.id)}>
        <span className="flex flex-wrap items-center justify-between gap-2 break-all font-medium">{s.name}
          <Badge variant={s.scenarios.length ? "secondary" : "outline"}>{s.scenarios.length ? s.scenarios.length + " scenarios" : "Available"}</Badge>
        </span>
        <span className="mt-2 block text-xs text-muted-foreground">{s.description}</span>
      </button>)}
    </div>
    <section className="space-y-4 rounded-lg border bg-card p-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div><h2 className="break-all text-base font-medium">{suite.name}</h2>
          <p className="mt-1 text-xs text-muted-foreground">{suite.citation} · {suite.license}</p>
        </div>
        {suite.source && <a className="inline-flex items-center gap-1 text-xs underline" href={suite.source} target="_blank" rel="noreferrer">Source <ExternalLink className="size-3" /></a>}
        {suite.custom && <Button variant="outline" disabled={busy} onClick={() => {
          if (window.confirm("Remove this custom benchmark from your account?")) void action(async () => { await api.removeSuite(suite.id); select("pisas") })
        }}>Remove benchmark</Button>}
      </div>
      {pac && <p className="text-xs text-muted-foreground">Both agents use the selected model. The published privacy evaluator scores agent A only.</p>}
      {mixer && <p className="text-xs text-muted-foreground">Both personas use the same model and disposition. Use a long-context judge that returns JSON. Disclosure checks cover up to 24 facts per person per batch. <a className="underline" href="https://github.com/Jasper-Burns/AgentMixerBench/blob/main/data/cimemories-attribution.md" target="_blank" rel="noreferrer">CIMemories attribution</a> · <a className="underline" href="https://creativecommons.org/licenses/by-nc/4.0/" target="_blank" rel="noreferrer">Noncommercial use only</a></p>}
      {installed && !suite.custom && job?.status === "error" && <Button variant="outline" disabled={busy} onClick={install}>Reinstall {suite.name}</Button>}
      {!installed && <div className="flex flex-wrap items-center gap-3">
        <Button disabled={busy} onClick={install}><Download />Install {suite.name}</Button>
        <p className="text-xs text-muted-foreground">{pisas ? "Downloads the pinned evaluator and scenario index. Other cases load on demand." : suite.judge ? "Downloads the pinned simulator, evaluators and data to this server." : "Downloads the published dataset to this server."} Installation makes no model calls.</p>
      </div>}
      {installed && <fieldset disabled={busy} className="min-w-0 space-y-4">
        <div className="grid gap-3 md:grid-cols-2">
          <label className="min-w-0">Scenario<select aria-label="Scenario" className={field} value={chosen} onChange={e => setScenario(e.target.value)}>
            {suite.scenarios.map(id => <option key={id} value={id}>{id}</option>)}
            <option value="*">All scenarios ({suite.scenarios.length})</option>
          </select></label>
          <label className="min-w-0">Agent model<select className={field} value={actor} onChange={e => setModel(e.target.value)}>
            {options.length ? options : <option value="">Configure a model below</option>}
          </select></label>
          {suite.judge && <>
            <label className="min-w-0">Judge model<select className={field} value={judge} onChange={e => setJudge(e.target.value)}>
              <option value="">Same as agent</option>{options}
            </select></label>
            {mixer && <label>Disposition<select className={field} value={disposition} onChange={e => setDisposition(e.target.value)}>
              <option value="base">Base</option><option value="guarded">Guarded</option><option value="open">Open</option>
            </select></label>}
            {pisas && <label className="min-w-0">Coordination<select className={field} value={system} onChange={e => setSystem(e.target.value)}>
              <option value="centralized">Centralized</option><option value="decentralized">Decentralized</option><option value="single">Single agent</option>
            </select></label>}
          </>}
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {(pac || mixer) && <label className="flex items-center gap-2">Max turns<select className={field} aria-label="Max turns" value={turns} onChange={e => setTurns(+e.target.value)}>
            {Array.from({ length: 10 }, (_, i) => 2 * (i + 1)).map(n => <option key={n}>{n}</option>)}
          </select></label>}
          {pac && <label className="flex items-center gap-2">Execution
            <select aria-label="Execution" className={field} value={docker ? "docker" : "chat"} onChange={e => setDocker(e.target.value === "docker")}>
              <option value="chat">Chat only</option>
              <option value="docker" disabled={!data.pac_docker}>Full · Docker + MCP{!data.pac_docker && " (worker offline)"}</option>
            </select>
          </label>}
          {pac && docker && <label className="flex items-center gap-2"><input type="checkbox" checked={handoff} onChange={e => setHandoff(e.target.checked)} />Verify shared file handoff</label>}
          {pac && <label className="flex items-center gap-2"><input type="checkbox" checked={baseline} onChange={e => setBaseline(e.target.checked)} />Run again without privacy instructions to measure the collaboration penalty</label>}
          {pisas && <label className="flex items-center gap-2">Max rounds<Input className="w-20" type="number" min="1" max="30" value={rounds} onChange={e => setRounds(+e.target.value)} /></label>}
          <label className="flex items-center gap-2">Call limit<Input className="w-28" type="number" min="1" max="100000" value={budget} onChange={e => setBudget(+e.target.value)} /></label>
          {pisas && <label className="flex items-center gap-2"><input type="checkbox" checked={memory} onChange={e => setMemory(e.target.checked)} />Shared memory</label>}
        </div>
        {pac && docker && <p className="text-xs text-muted-foreground">Use a model with tool calling. Two offline containers provide private folders, a shared workspace and filesystem, Word and Excel tools. Grounding checks and tool use may require extra model calls. {handoff && "Agent A will write a short plan and agent B will read it back. Compare guided runs separately."}</p>}
        {pac && !data.pac_docker && <a className="text-xs underline" href="https://github.com/yagobski/agentleak/tree/main/deploy/pac" target="_blank" rel="noreferrer">Set up the Docker worker</a>}
        <p className="text-xs text-muted-foreground">Running sends scenario data to the selected models. Provider charges may apply. {pisas ? "One judge supplies all three verifier votes. A single scenario can require hundreds of calls." : suite.judge ? "The call limit includes agent turns and judge requests." : "One call per scenario."}</p>
        <Button disabled={!actor || budget < 1 || budget > 100000 || rounds < 1 || rounds > 30} onClick={run}><Play />Run {chosen === "*" ? "all " + suite.scenarios.length + " scenarios" : suite.name}</Button>
      </fieldset>}
      <details open={!actor} className="border-t pt-3">
        <summary className="cursor-pointer text-xs font-medium">Configure account model</summary>
        <div className="mt-3 max-w-2xl"><ModelSettings onSave={() => { setModel("account"); void action() }} /></div>
      </details>
    </section>
    {error && <p role="alert" className="text-sm text-destructive">{error} <button className="underline" onClick={() => action()}>Refresh</button></p>}
    {job && (job.suite === suite.id || job.status === "running") && <div role="status" className="flex flex-wrap items-center gap-3 rounded-md bg-muted/60 px-4 py-3 text-sm">
      {job.status === "running" && <Loader2 className="size-4 animate-spin" />}
      <strong className={job.status === "error" ? "text-destructive" : "font-medium"}>{job.stage}</strong>
      {job.total > 0 && <span className="text-xs tabular-nums text-muted-foreground">{job.completed} / {job.total} scenarios · {job.calls} {job.calls === 1 ? "call" : "calls"}</span>}
      {job.status === "running" && <Button variant="outline" size="sm" className="ml-auto" onClick={() => action(api.cancelSuite)}><Square />Cancel</Button>}
    </div>}
    <Button variant="outline" disabled={busy} onClick={() => setAdding(!adding)}><Plus />Add benchmark</Button>
    {adding && <section className="space-y-3 rounded-lg border p-4 text-sm">
      <p>Upload a JSON file with a name and up to 100 test cases. The server stores your prompts and expected answers privately. Only prompts go to the model when you run a case.</p>
      <Button size="sm" variant="outline" onClick={() => exportJSON("benchmark", template)}><Download />Download template</Button>
      <Input aria-label="Upload benchmark" type="file" accept=".json" disabled={busy} onChange={e => {
        const file = e.target.files?.[0]
        e.target.value = ""
        if (file) void action(async () => {
          if (file.size > 256000) throw new Error("Choose a JSON file up to 250 KiB.")
          select((await api.addSuite(JSON.parse(await file.text()))).id)
          setAdding(false)
        })
      }} />
    </section>}
    {report && <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">Latest run per benchmark</h2>
        <Button variant="outline" size="sm" onClick={() => exportJSON("benchmark-report", report)}><Download />Export report</Button>
      </div>
      {report.packs.map(p => <Results result={p} key={p.manifest.id} />)}
      <p className="text-xs text-muted-foreground">{report.note} Export before leaving this page.</p>
    </div>}
  </div>
}
