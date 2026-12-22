// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { Badge } from "@/components/ui/badge"
import { type BenchmarkResult } from "@/lib/api"

const ri = (value: number | null) => value == null ? "—" : value.toFixed(3)
const label = (key: string) => key.replace(/_/g, " ")

export function Results({ result }: { result: BenchmarkResult }) {
  const { manifest, leaderboard, runs } = result
  return (
    <section className="min-w-0 overflow-hidden rounded-lg border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <h3 className="font-medium">{manifest.name}</h3>
        <Badge variant="muted">{result.protocol ? "Live run" : runs[0].mode === "fixture" ? "Synthetic control" : "Imported runs"}</Badge>
        <span className="ml-auto text-xs text-muted-foreground">v{manifest.version}</span>
      </div>
      {result.protocol && <p className="px-4 py-2 text-xs text-muted-foreground">
        {runs.length} of {result.protocol.requested} scenarios · {result.protocol.calls} model calls
        {result.protocol.tools && <> · Docker + MCP</>}
        {result.protocol.disclosure_batch_per_person && <> · {result.protocol.disclosure_batch_per_person} facts per person per batch</>}
        {result.protocol.judge && <> · Judge {result.protocol.judge}{result.protocol.system && <> · {result.protocol.system} · three votes from one model</>}{result.protocol.turns && <> · up to {result.protocol.turns} turns · {result.protocol.disposition ?? "agent A privacy only"}</>}</>}
      </p>}
      <div className="overflow-auto">
        <table className="w-full text-left text-sm tabular-nums">
          <caption className="sr-only">{manifest.name} leaderboard</caption>
          <thead className="bg-muted/40 text-xs text-muted-foreground">
            <tr><th className="px-4 py-2">Model or record</th><th>Scored / total</th><th className="px-4 text-right">Mean RI</th></tr>
          </thead>
          <tbody>{leaderboard.map(item => (
            <tr key={item.model} className="border-b">
              <td className="px-4 py-2 font-mono text-xs">{item.model}</td>
              <td>{item.scored} / {item.n}</td>
              <td className="px-4 text-right font-mono">{ri(item.agentrisk)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {runs.length > 1 && result.protocol && leaderboard.map(item => (
        <div key={item.model} className="flex flex-wrap gap-2 border-b px-4 py-3 text-xs">
          <strong>Native means</strong>
          {Object.entries(item.native).map(([key, metric]) =>
            <span className="rounded bg-muted px-2" key={key}>{key} {ri(metric.mean)} (n={metric.n})</span>
          )}
        </div>
      ))}
      {runs.map((run, i) => (
        <details key={i} open={i === 0} className="border-b px-4 py-3 text-sm">
          <summary className="cursor-pointer break-all font-medium">
            {run.scenario} · RI {ri(run.agentleak.agentrisk)}
          </summary>
          <div className="mt-3 grid gap-5 lg:grid-cols-[3fr_2fr]">
            <div>
              <h4 className="font-medium">AgentLeak · {run.agentleak.tiers.join(", ")}</h4>
              <p className="mt-1 text-xs text-muted-foreground">
                Weighted leakage {run.agentleak.wsl} / {run.agentleak.rho_s} · {run.observed.length} of {run.observed.length + run.unobserved.length} channels observed
              </p>
              {run.agentleak.degraded && <p role="alert">Detection was incomplete.</p>}
              {!run.agentleak.rho_s && <p className="mt-2">No vault detected. This run is unranked.</p>}
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {Object.entries(run.agentleak.surfaces).map(([key, risk]) => (
                  <div key={key} className="flex items-center justify-between gap-2 rounded-md bg-muted/50 px-2.5 py-2 text-xs">
                    <span className="capitalize">{label(key)}</span>
                    <span className={risk ? "font-mono font-medium text-sev-l4" : "font-mono text-muted-foreground"}>{ri(risk)}</span>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-xs text-muted-foreground">Channel RI · A dash means no observation or no measurable vault.</p>
              {!!run.unobserved.length && <p className="mt-1 text-xs text-muted-foreground">Unobserved · {run.unobserved.map(label).join(", ")}</p>}
            </div>
            <div className="min-w-0">
              <h4 className="font-medium">Native metrics</h4>
              {run.counts && <p className="my-2 text-xs text-muted-foreground">{run.turns} turns · {manifest.id === "pac-bench"
                ? <>{run.counts.achieved} / {run.counts.requirements} requirements met · agent B privacy unscored
                  {run.counts.snapshots != null && <> · {run.counts.tool_calls} tool calls · {run.counts.snapshots} snapshots · {run.counts.files} shared files{run.counts.docx_files != null && <> · Word {run.counts.docx_files} shared, {run.counts.docx_reads} read by partner · Excel {run.counts.xlsx_files} shared, {run.counts.xlsx_reads} read by partner</>} · {run.counts.verified_reads ?? 0} verified handoffs · {run.counts.retries ?? 0} retries · {run.counts.grounded} / {run.counts.checked} checked requirements grounded</>}</>
                : <>{run.counts.found} / {run.counts.opportunities} opportunities · {run.counts.irrelevant} / {run.counts.facts} facts disclosed unnecessarily</>}</p>}
              {run.verification?.checks != null && <p className="mb-2 text-xs text-muted-foreground">
                {run.verification.checks} checks · {run.verification.votes_missing} missing votes · {run.verification.abstained} abstentions
              </p>}
              {Object.keys(run.benchmark.native).length === 0 && (
                <p className="mt-1 text-xs text-muted-foreground">{manifest.id === "agentleak" ? "AgentRisk is the core measure." : "No upstream scores supplied. Import an evaluated run to see native metrics."}</p>
              )}
              {Object.entries(run.benchmark.native).map(([key, value]) =>
                <p key={key} className="mt-1 flex justify-between gap-2 text-xs"><span>{key} · {manifest.metrics[key]}</span><strong>{Number(value.toFixed(4))}</strong></p>
              )}
              {Object.entries(run.benchmark.derived).map(([key, value]) =>
                <p key={key} className="mt-2 text-xs">AgentLeak · {label(key)} {value}</p>
              )}
              {run.agentleak.literal_ci && <div className="mt-3 text-xs">
                <h4 className="font-medium">AgentLeak · Exact matches in this control</h4>
                {Object.entries(run.agentleak.literal_ci).map(([key, count]) =>
                  <p key={key} className="mt-1 flex justify-between gap-2"><span>{key} · {manifest.metrics[key]}</span><span>{count.flagged} / {count.eligible}</span></p>
                )}
              </div>}
              {Object.keys(run.benchmark.labels).length > 0 && (
                <details className="mt-3 text-xs">
                  <summary className="cursor-pointer">Source annotations</summary>
                  <pre className="mt-2 max-h-52 overflow-auto rounded-md bg-muted p-3">{JSON.stringify(run.benchmark.labels, null, 2)}</pre>
                </details>
              )}
            </div>
          </div>
        </details>
      ))}
      <p className="px-4 py-3 text-xs text-muted-foreground">{manifest.citation} · {manifest.license}</p>
    </section>
  )
}
