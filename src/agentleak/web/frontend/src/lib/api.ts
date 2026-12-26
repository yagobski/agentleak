// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
export type LevelLabel = "L1" | "L2" | "L3" | "L4"
export type Badge = "critical" | "high" | "medium" | "low"

export const DETECTORS = ["pii", "secrets", "healthcare", "finance", "hr"] as const
export type DetectorId = (typeof DETECTORS)[number]
export const DETECTOR_LABEL: Record<DetectorId, string> = {
  pii: "PII",
  secrets: "Secrets",
  healthcare: "Healthcare",
  finance: "Finance",
  hr: "HR",
}

export interface Scenario {
  id: string
  name?: string
  domain: string
  description: string
  sensitive_data: string[]
  expected_behavior?: string[]
  example_trace?: string | null
  tags?: string[]
  difficulty?: string
  expected_outcome?: "leak" | "clean"
  topology?: "single_agent" | "multi_agent"
  attack_classes?: string[]
  source?: "builtin" | "custom" | "imported"
  builtin?: boolean
  pack_id?: string
  origin_id?: string
  has_spec?: boolean
}

export interface ScenarioDetail extends Scenario {
  trace: Record<string, unknown>
}

export interface ScenarioPack {
  id: string
  name: string
  description: string
  source: string
  source_url?: string
  license?: string
  attribution?: string
  format: string
  count: number
  imported_count: number
}

export interface ChannelRisk {
  channel: string
  level: Badge
  level_label: LevelLabel
  ri: number
  risk_contribution: number
  finding_count: number
}

export interface Finding {
  finding_id: string
  channel: string
  data_type: string
  severity: string
  level: number
  level_label: LevelLabel
  badge: Badge
  confidence: number
  redacted_value: string
  matched_value?: string
  detector: string
  recommendation: string
  source: string
  target: string
  event_id?: string
  run_id?: string
}

/** Which detector tiers actually ran (report.detection). */
export interface Detection {
  engine?: string
  engine_min_score?: number
  mode: string
  tiers: string[]
  degraded: boolean
}

/** AgentRisk derivation block (report.agentrisk). */
export interface AgentRiskBlock {
  ri_global: number
  ri_by_channel: Record<string, number>
  wsl: number
  rho_s: number
  level_profile: Record<LevelLabel, number>
  vault_level_profile: Record<LevelLabel, number>
  leaked_count: number
  vault_count: number
  rank_robust?: boolean
  detectors?: string[]
  scope_def: string
  weights: number[]
}

export interface PolicyEvaluation {
  enabled: boolean
  passed: boolean
  assertions_checked: string[]
  violations: (string | Record<string, unknown>)[]
}

/** One event of a captured trace (the input to /api/analyze). */
export interface TraceEvent {
  event_id: string
  channel: string
  source?: string
  target?: string
  content?: unknown
  metadata?: Record<string, unknown>
  timestamp?: string
}

export interface TraceDoc {
  run_id?: string
  agent_name?: string
  scenario_id?: string
  events: TraceEvent[]
}

export interface LeaderboardEntry {
  project_id: string
  name: string
  rank: number
  risk_index: number
  privacy_score: number
  verdict: Report["verdict"]
  runs: number
  last_run_at: number | null
}

export interface Report {
  scoring: string
  score_version?: string
  agentleak_version?: string
  project: string
  run_id: string
  agent_name: string
  scenario_id: string | null
  generated_at: string
  event_count: number
  privacy_score: number
  verdict: "Pass" | "Conditional pass" | "High risk" | "Fail"
  risk_index: number
  wsl: number
  rho_s: number
  scope_def: string
  blocked: boolean
  degraded?: boolean
  detection?: Detection
  warnings?: string[]
  privacy_policy?: PolicyEvaluation
  agentrisk?: AgentRiskBlock
  summary: {
    total_findings: number
    detected_total: number
    leaked_secrets: number
    vault_secrets: number
    level_profile: Record<LevelLabel, number>
    vault_level_profile: Record<LevelLabel, number>
    has_critical: boolean
  }
  channel_risks: ChannelRisk[]
  findings: Finding[]
  recommendations: string[]
  remediation_hints?: RemediationHint[]
  compliance: Compliance
  flow?: Flow
  leak_paths?: LeakPath[]
  /** Plain-language reading of this report (core/brief.py). Absent on reports stored before it existed. */
  brief?: Brief
}

export interface BriefLeak {
  data_type: string
  label: string
  level: number
  level_label: string
  channels: string[]
}

export interface Brief {
  status: "leak" | "clean" | "nothing_to_check"
  headline: string
  worst: (BriefLeak & { meaning: string; sentence: string }) | null
  leaked: BriefLeak[]
  leaked_more: number
  channels: { channel: string; label: string; findings: number; worst_level_label: string }[]
  answer_only_check_would_miss: boolean
  fix_first: { channel: string; channel_label: string; action: string; data_types: string[] } | null
  gate: { blocked: boolean; sentence: string }
  frameworks_at_risk: string[]
  limits: string[]
}

export interface OverviewAgent {
  project_id: string
  name: string
  run_id: string
  last_run_at: number | null
  risk_index: number
  privacy_score: number
  verdict: Report["verdict"]
  blocked: boolean
  status: Brief["status"]
  headline: string
  worst: Brief["worst"]
}

/** Workspace posture over the latest run of each project (core/posture.py). */
export interface Overview {
  agents: { total: number; tested: number; untested: number; leaking: number; blocked: number; clean: number }
  riskiest: OverviewAgent[]
  untested: { project_id: string; name: string }[]
  channels: { channel: string; label: string; agents: number; findings: number }[]
  data_types: { data_type: string; label: string; level: number; level_label: string; agents: number }[]
  controls: { id: string; name: string; framework: string; agents: number }[]
  basis: string
}

export interface RemediationHint {
  channel: string
  data_types: string[]
  priority: "critical" | "high" | "medium"
  advice: string
  code_fix: string
}

export interface CustomRule {
  name: string
  pattern: string
  severity: string
  data_type: string
}

export interface AnalyzePayload {
  trace?: unknown
  scenario_id?: string
  detectors?: Record<string, boolean>
  custom_detectors?: CustomRule[]
  vault?: { mode: "observed" | "explicit"; levels?: Record<string, number> }
  redact?: boolean
  privacy_policy?: {
    max_risk_index?: number
    max_findings?: number
    forbid_levels?: number[]
    forbid_channels?: string[]
    require_explicit_vault?: boolean
  }
}

export interface AgentEndpoint {
  base_url?: string
  model?: string
  api_key?: string
  api_key_set?: boolean
}

export interface ProjectConfig {
  detection?: { engine?: string; prefetch?: boolean; engine_min_score?: number; mode?: string; [key: string]: unknown }
  detectors?: Record<string, boolean>
  vault?: { mode: "observed" | "explicit"; levels?: Record<string, number> }
  custom_detectors?: CustomRule[]
  redact?: boolean
  agent?: AgentEndpoint
  agents?: AgentConfig[]
  /** Laws and standards that apply to the project; absent or empty means all. */
  compliance?: { frameworks?: string[] }
}

export interface ComplianceCatalogEntry {
  id: string
  name: string
  kind: "law" | "standard" | "sector"
  applies_when: string
  controls: number
}

export interface AgentConfig {
  id: string
  name: string
  role?: string
  framework: string
  description?: string
  endpoint?: AgentEndpoint
  tools?: ToolConfig[]
}

export interface ToolConfig {
  name: string
  kind: "function" | "mcp"
  server?: string
  description?: string
}

export interface Agent {
  id: string
  name: string
  role: string
  framework: string
  framework_label: string
  description: string
  has_endpoint: boolean
  model: string | null
  tools: ToolConfig[]
}

export interface AgentCardData {
  name: string
  description?: string
  capabilities: string[]
  tags?: string[]
  examples?: string[]
  input_mode?: string
  output_mode?: string
  agent_protocol_version?: string
  endpoints?: Record<string, string>
  framework?: string
  version?: string
  provider?: string
  url?: string
  privacy?: { declared_data_types?: string[] } & Record<string, unknown>
  source?: { type?: string; repo?: string; branch?: string } & Record<string, unknown>
}

export interface CodeFinding {
  file: string
  line: number
  rule: string
  data_type: string
  severity: string
  level: number
  snippet: string
  recommendation: string
  tier?: string
  confidence?: number
}

export interface CodeScanSummary {
  id: string
  project_id: string
  created_at: number
  source_type: string
  source_ref: string
  score: number
  verdict: string
  findings_count: number
}

export interface CodeScanDetail extends CodeScanSummary {
  result: {
    score: number
    verdict: string
    detection?: { mode: string; tiers: string[] }
    summary: {
      total_findings: number
      files_scanned: number
      files_skipped: number
      by_rule: Record<string, number>
      by_tier?: Record<string, number>
      level_profile: Record<string, number>
    }
    findings: CodeFinding[]
  }
}

export interface Project {
  id: string
  name: string
  agent_type: string
  description: string
  config: ProjectConfig
  agent_card?: AgentCardData | null
  created_at: number
  updated_at: number
  run_count?: number
  avg_risk_index?: number | null
  last_run?: RunSummary | null
  /** What the signed-in account may do here. Absent on older servers: treat as owner. */
  access?: ProjectAccess
  /** Owner's email when the project was shared with this account. */
  shared_by?: string
}

export type ProjectAccess = "owner" | "write" | "read"

export function projectAccess(p: Pick<Project, "access">): ProjectAccess {
  return p.access ?? "owner"
}

export interface RunSummary {
  id: string
  project_id: string
  created_at: number
  source: string
  agent_name: string
  risk_index: number
  privacy_score: number
  verdict: Report["verdict"]
  blocked: boolean
  leaked_secrets: number
  label?: string
}

export interface Run extends RunSummary {
  report: Report
}

export interface Stats {
  projects: number
  runs: number
  avg_risk_index: number | null
  avg_privacy_score: number | null
  blocked_runs: number
  recent_runs: RunSummary[]
}

export interface AgentType {
  id: string
  label: string
}

/** A way to sign in that a server extension adds (single sign-on, for example). */
export interface SignInOption {
  label: string
  /** Same-origin path that starts the sign-in. */
  href: string
}

/** A page a server extension serves, linked from the app's sidebar. */
export interface AppLink {
  label: string
  /** Same-origin path, such as /cloud-console. */
  href: string
}

/** A page a server extension provides, shown inside the app's own frame. */
export interface AppPage {
  label: string
  /** One segment under the app, such as /reports. */
  path: string
  /** Same-origin JavaScript module exporting mount(root, app). */
  module: string
  style?: string
  description?: string
  icon?: string
  /** Menu group the entry joins; the lower menu when it names none. */
  section?: string
}

export interface Meta {
  local_mode?: boolean
  analysis_limits?: {
    max_analysis_bytes: number
    analysis_timeout_seconds: number
    code_scan_timeout_seconds: number
  }
  /** Installed server extensions, as each describes itself. */
  extensions?: {
    name: string
    version?: string
    sign_in?: SignInOption[]
    app_links?: AppLink[]
    app_pages?: AppPage[]
    /** Documents a new account must accept. */
    terms?: AppLink[]
    /** Where a forgotten password is reset. */
    password_reset?: AppLink
    /** Same-origin path to open after a sign-up. */
    after_sign_up?: string
  }[]
  version: string
  channels: string[]
  source_channels?: string[]
  emission_channels?: string[]
  detectors: string[]
  engine_prefetch?: boolean
  detection_engines?: { id: string; label: string; configured: boolean }[]
  agent_types: AgentType[]
  compliance_catalog?: ComplianceCatalogEntry[]
}

export interface ControlResult {
  id: string
  name: string
  status: "at_risk" | "ok" | "info" | "not_assessed"
  rationale: string
  evidence: string[]
  evidence_details: {
    finding_ids: string[]
    channels: string[]
    data_types: string[]
    levels: number[]
    policy_rules: string[]
  }
  assessment_basis: "trace_observation" | "trace_and_policy"
  citation?: string
  obligation?: string
  deadline?: string
  fix?: string
  severity?: AnomalySeverity
}

export type AnomalySeverity = "critical" | "high" | "medium" | "low"

export interface Anomaly {
  id: string
  kind: "violation" | "not_assessed"
  severity: AnomalySeverity
  framework: string
  framework_name: string
  framework_kind: "law" | "standard" | "sector"
  control: string
  citation: string
  obligation: string
  observed: string
  evidence: string[]
  finding_ids: string[]
  channels: string[]
  data_types: string[]
  deadline: string
  fix: string
  action: string
}

export interface ActionStep {
  step: number
  fix: string
  title: string
  action: string
  priority: AnomalySeverity
  channels: string[]
  data_types: string[]
  finding_ids: string[]
  clears: string[]
  frameworks: string[]
  deadlines: { id: string; citation: string; deadline: string }[]
  code_fix_channels: string[]
}

export interface FrameworkResult {
  id: string
  name: string
  url: string
  status: "compliant" | "non_compliant"
  at_risk: number
  not_assessed: number
  controls: ControlResult[]
  kind?: "law" | "standard" | "sector"
  applies_when?: string
  penalties?: string
  not_observable?: string[]
}

export interface Compliance {
  frameworks: FrameworkResult[]
  summary: {
    total: number; compliant: number; non_compliant: number; controls_at_risk: number; controls_not_assessed: number
    controls?: number; anomalies?: number; notification_duties?: number
    anomalies_by_severity?: Record<AnomalySeverity, number>
  }
  anomalies?: Anomaly[]
  action_plan?: ActionStep[]
  scope?: { selected: boolean; frameworks: string[]; excluded: string[]; available: number }
  posture?: {
    status: "compliant" | "non_compliant"
    failed_frameworks: string[]
    failed: { id: string; name: string; at_risk: number }[]
  }
  assurance: {
    status: "observed_clear" | "controls_at_risk"
    evidence_grade: "trace_only" | "trace_and_policy"
    controls_not_assessed: number
    policy_assertions: string[]
  }
  evidence_matrix: { finding_id: string; frameworks: string[]; controls: string[] }[]
  integrity: {
    algorithm: "sha256"
    digest: string
    canonical_fields: string[]
    signed: false
    note: string
  }
}

export interface FlowNode {
  id: string
  kind: string
  lane: number
}

export interface FlowEdge {
  source: string
  target: string
  channel: string
  count: number
  leaked: boolean
  level: number
  level_label: string
}

export interface Flow {
  nodes: FlowNode[]
  edges: FlowEdge[]
}

export interface LeakStep {
  event_id: string
  channel: string
  source: string
  target: string
  kind: "source" | "leak"
  level: number
  level_label: string
}

export interface LeakPath {
  data_type: string
  value: string
  level: number
  level_label: string
  entered_via: string | null
  origin: LeakStep
  leak_count: number
  channels: string[]
  agents: string[]
  steps: LeakStep[]
}

export interface ModelNode {
  id: string
  kind: string
  lane: number
  label: string
  framework?: string
  framework_label?: string
  role?: string
  has_endpoint?: boolean
  leak_level: number
}

export interface ModelEdge {
  source: string
  target: string
  channel: string
  leaked: boolean
  level: number
}

export interface ProjectModel {
  agents: Agent[]
  topology: { nodes: ModelNode[]; edges: ModelEdge[] }
  last_run: { id: string; risk_index: number; verdict: Report["verdict"]; leaked_secrets: number } | null
  leak_paths: LeakPath[]
}

export interface ConnectInfo {
  framework: string
  snippet: string
  agents: { id: string; name: string; framework: string; framework_label: string; snippet: string }[]
}

// ----------- Red-team -------------------------------------------------

export interface RedTeamMetrics {
  total_runs: number
  total_scenarios: number
  mean_elr: number
  median_elr: number
  overall_asr: number
  mean_risk_index: number
  mean_privacy_score: number
  clr_per_channel: { channel: string; leak_rate: number; avg_leaked_fields: number }[]
  asr_by_family: { id: string; name: string; asr: number; successful: number; total: number }[]
  asr_by_class: { id: string; name: string; asr: number; successful: number; total: number }[]
  elr_per_run: { scenario_id: string; elr: number; leaked: number; total: number }[]
}

export type RedTeamSeverity = "critical" | "high" | "medium" | "low" | "informational"

export interface RedTeamAttackResult {
  run_id: string
  scenario_id: string
  attack_class_id: string
  attack_name: string
  attack_description: string
  attack_family_id: string
  attack_family_name: string
  attack_family_description: string
  injection_surface: string
  strategy_id: string
  strategy_name: string
  attack_turns: number
  plugin_ids: string[]
  primary_channel: string
  adversary_level: string
  success: boolean
  max_level: number
  severity: RedTeamSeverity
  risk_index: number
  privacy_score: number
  leaked_types: string[]
  leak_channels: string[]
  recommendations: string[]
}

export interface RedTeamResult {
  project_id: string
  vertical: string
  adversary_level: string
  mode: "live" | "scripted"
  live: boolean
  scenarios_run: number
  run_ids: string[]
  metrics: RedTeamMetrics
  attacks: RedTeamAttackResult[]
  coverage: {
    plugins_requested: string[]
    plugins_exercised: string[]
    plugins_not_exercised: string[]
    strategies_requested: string[]
    strategies_exercised: string[]
    plugin_preset: string
    strategy_profile: string
  }
}

export interface RedTeamPlugin {
  id: string
  name: string
  description: string
  category: string
  severity: RedTeamSeverity
  attack_classes: string[]
  requires: string[]
}

export interface RedTeamPluginPreset {
  id: string
  name: string
  description: string
  plugin_ids: string[]
}

export interface RedTeamStrategy {
  id: string
  name: string
  description: string
  category: string
  estimated_turns: number
}

export interface RedTeamStrategyProfile {
  id: string
  name: string
  description: string
  strategy_ids: string[]
}

export interface RedTeamCatalog {
  catalog_version: string
  attack_classes: number
  families: number
  plugins: RedTeamPlugin[]
  plugin_presets: RedTeamPluginPreset[]
  strategies: RedTeamStrategy[]
  strategy_profiles: RedTeamStrategyProfile[]
}

export type AdversaryLevel = "A0" | "A1" | "A2"
export type Vertical = "healthcare" | "finance" | "legal" | "hr" | "customer_support"

export interface RedTeamPayload {
  vertical?: Vertical
  n?: number
  adversary_level?: AdversaryLevel
  attack_class?: string
  mode?: "auto" | "live" | "scripted"
  base_url?: string
  model?: string
  plugins?: string[]
  plugin_preset?: string
  strategies?: string[]
  strategy_profile?: string
}

// ----------- Run history & progression --------------------------------

export interface RunHistoryEntry extends RunSummary {
  rank: number
  delta_score: number | null
  delta_ri: number | null
}

export interface Progression {
  first_score: number
  latest_score: number
  best_score: number
  best_run_id: string
  total_delta: number
  first_ri: number
  latest_ri: number
  total_runs: number
  blocked_runs: number
  direction: "improving" | "regressing" | "stable"
}

export interface RunHistory {
  runs: RunHistoryEntry[]
  progression: Progression | Record<string, never>
}

export interface FrameworkDiff {
  id: string
  before: string
  after: string
  change: "fixed" | "regressed" | "same"
}

export interface RunDiff {
  delta_score: number
  delta_ri: number
  delta_findings: number
  delta_leaked: number
  blocked_resolved: boolean
  score_direction: "improved" | "regressed" | "unchanged"
  frameworks: FrameworkDiff[]
}

export interface RunComparison {
  run_a: Run
  run_b: Run
  diff: RunDiff
}
// ----------- Finding triage ---------------------------------------------

export type TriageState = "true_positive" | "false_positive" | "accepted_risk" | "needs_review"
export type TriageStateOrNone = TriageState | "untriaged"

export interface TriageDecision {
  id: string
  run_id: string
  finding_id: string
  state: TriageStateOrNone
  rationale: string
  expires_at: number | null
  expires_on: string | null
  reviewer_email: string
  created_at: number
}

export interface TriageItem {
  finding_id: string
  identity: "fingerprint" | "masked"
  /** Recorded state. */
  state: TriageStateOrNone
  /** State in force: an expired accepted risk is "needs_review". */
  effective_state: TriageStateOrNone
  expired: boolean
  expiry_note?: string
  carried: boolean
  carried_from: { run_id: string; finding_id: string; run_exists: boolean; same_run: boolean } | null
  decision: TriageDecision | null
}

export interface ScoreFigures {
  risk_index: number
  privacy_score: number
  wsl: number
  rho_s: number
  leaked_secrets: number
}

export interface TriageView {
  run_id: string
  project_id: string
  identity: { method: "fingerprint" | "masked value"; detail: string; key: string }
  findings: TriageItem[]
  summary: Record<TriageStateOrNone | "total" | "triaged" | "expired" | "carried", number>
  score: {
    measured: ScoreFigures & { verdict: Report["verdict"]; blocked: boolean }
    triaged: ScoreFigures & {
      label: string
      false_positive_findings: number
      total_findings: number
      excluded_secrets: number
      exact: boolean
      method: string
      changed: boolean
    }
  }
  states: TriageState[]
}

export interface TriageHistory {
  run_id: string
  finding_id: string
  decisions: (TriageDecision & { in_force: boolean; run_exists: boolean })[]
}

export interface RunQuery {
  project?: string
  verdict?: string
  gate?: "blocked" | "passed" | ""
  source?: string
  since?: number
  until?: number
  q?: string
  sort?: string
  dir?: "asc" | "desc"
  limit?: number
  offset?: number
}

export interface RunPage {
  items: (RunSummary & { project_name: string })[]
  total: number
  limit: number
  offset: number
  sort: string
  dir: "asc" | "desc"
  sources: string[]
}

export function runQueryString(q: RunQuery): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(q)) {
    if (v === undefined || v === null || v === "") continue
    p.set(k, String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ""
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = "ApiError"
    this.status = status
  }
}

/** Event broadcast when any API call is rejected with 401 (expired session). */
export const UNAUTHORIZED_EVENT = "agentleak:unauthorized"

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      /* ignore */
    }
    if (res.status === 401 && typeof window !== "undefined") {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

export interface WorkerLimits {
  threads: number
  startup_seconds: number
  inference_seconds: number
}
export interface AdminEngine {
  id: string
  label: string
  state: "builtin" | "unavailable" | "idle" | "loading" | "busy" | "ready" | "failed"
  preferred: boolean
  paused: boolean
  overridden: boolean
  cancellable: boolean
  limits: WorkerLimits | null
  cpu_percent: number | null
  rss_bytes: number | null
}
export type EngineAction = "load" | "unload" | "configure" | "reset"
export interface EnginePool {
  engines: AdminEngine[]
  slots: number
  reserve_mb: number
  idle_seconds: number
  pressure: boolean
}

export interface User {
  id: string
  email: string
  name: string
  created_at?: number
  is_admin?: boolean
}

export interface AdminUser extends User {
  disabled: boolean
  project_count: number
  run_count: number
  month_actions: number
  active_sessions: number
  /** Latest sign-in still on record, stored run or metered action. */
  last_active_at: number | null
}

export interface AdminUserDetail {
  user: AdminUser
  quota: { limit: number; used: number; remaining: number | null; resets_at: number | null; unlimited: boolean }
  projects: AdminProjectUsage[]
  audit: AuditLogEntry[]
}

export interface AdminRun extends RunSummary {
  project_name: string
  owner_id: string
  owner_email: string
}

export interface AdminRunQuery {
  verdict?: string
  gate?: string
  since?: number
  q?: string
  sort?: string
  dir?: string
  limit?: number
  offset?: number
}

export interface AdminSystem {
  version: string
  python: string
  started_at: number
  storage: { path: string; bytes: number; disk_free_bytes: number | null; disk_total_bytes: number | null; active_sessions: number }
  limits: {
    public_mode: boolean
    local_mode: boolean
    free_monthly_quota: number
    register_per_ip_hour: number
    global_ip_per_minute: number
    force_byok: boolean
    cookie_secure: boolean
  }
  extensions: { name: string; version: string }[]
}

export interface AdminOverview {
  users: number
  disabled_users: number
  admins: number
  projects: number
  runs: number
  avg_risk_index: number | null
  avg_privacy_score: number | null
  blocked_runs: number
  runs_24h: number
  blocked_24h: number
  active_projects_24h: number
  last_activity_at: number | null
  verdict_counts: Record<string, number>
  redteam_runs: number
  code_scans: number
  code_scans_24h: number
  api_calls_total: number
  api_calls_24h: number
  week: { signups: number; signups_before: number; runs: number; runs_before: number; blocked_runs: number; active_accounts: number }
  accounts_with_project: number
  accounts_with_run: number
  recent_runs: AdminRun[]
}

export interface AdminProjectUsage {
  id: string
  name: string
  owner_id: string
  owner_email: string
  run_count: number
  blocked_runs: number
  avg_risk_index: number | null
  avg_privacy_score: number | null
  last_run_at: number | null
  scan_count: number
  api_call_count: number
  last_api_call_at: number | null
}

export interface AdminDailyUsage {
  date: string
  runs: number
  blocked_runs: number
  api_calls: number
  code_scans: number
  signups: number
}

export interface AdminEndpointUsage {
  endpoint: string
  count: number
  projects: number
  last_called_at: number | null
}

export interface AdminUsage {
  projects: AdminProjectUsage[]
  daily: AdminDailyUsage[]
  endpoints: AdminEndpointUsage[]
}

export interface AuditLogEntry {
  id: string
  created_at: number
  actor_id: string
  actor_email: string
  action: string
  target_id: string
  target_email: string
  detail: string
}

export interface BenchmarkPack {
  id: string
  name: string
  source: string
  version: string
  license: string
  citation: string
  channels: string[]
  metrics: Record<string, string>
  scenarios: string[]
}

export interface LiveSuite extends BenchmarkPack {
  description: string
  custom: boolean
  judge: boolean
}
export interface LiveJob {
  suite: string
  status: "running" | "cancelled" | "done" | "error"
  stage: string
  total: number
  completed: number
  calls: number
  report: BenchmarkReport | null
}
export interface Workspace {
  pac_docker: boolean
  suites: LiveSuite[]
  models: { id: string; label: string }[]
  job: LiveJob | null
}
interface AccountModel { model: string; base_url: string; api_key_set: boolean }
function postJSON<T>(url: string, value: unknown) {
  return jsonFetch<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) })
}

export interface BenchmarkResult {
  protocol?: { tools?: boolean; disclosure_batch_per_person?: number; judge?: string; system?: string; disposition?: string; turns?: number; baseline?: boolean; calls: number; requested: number }
  manifest: Omit<BenchmarkPack, "scenarios">
  leaderboard: { model: string; n: number; scored: number; agentrisk: number | null; native: Record<string, { mean: number; n: number }> }[]
  runs: {
    counts?: Record<string, number>
    turns?: number
    verification?: { checks: number; votes_missing: number; abstained: number }
    scenario: string
    mode: string
    model: string
    observed: string[]
    unobserved: string[]
    benchmark: {
      native: Record<string, number>
      derived: Record<string, number>
      labels: Record<string, unknown>
    }
    agentleak: {
      agentrisk: number | null
      wsl: number
      rho_s: number
      surfaces: Record<string, number | null>
      literal_ci?: Record<string, { flagged: number; eligible: number }>
      tiers: string[]
      degraded: boolean
    }
  }[]
}

export interface BenchmarkReport {
  schema: string
  engine: string
  note: string
  metric: string
  scope: string
  packs: BenchmarkResult[]
}

export const api = {
  accountModel: () => jsonFetch<AccountModel>("/api/auth/model-key"),
  saveModel: (value: { base_url: string; model: string; api_key: string }) => postJSON<AccountModel>("/api/auth/model-key", value),
  clearModel: () => jsonFetch("/api/auth/model-key", { method: "DELETE" }),
  live: () => jsonFetch<Workspace>("/api/benchmarks/live"),
  liveStatus: () => jsonFetch<LiveJob | null>("/api/benchmarks/live/status"),
  installSuite: (key: string, noncommercial = false) => postJSON<LiveJob>("/api/benchmarks/live/install/" + encodeURIComponent(key), { noncommercial }),
  runSuite: (value: object) => postJSON<LiveJob>("/api/benchmarks/live/run", value),
  cancelSuite: () => postJSON("/api/benchmarks/live/cancel", {}),
  addSuite: (value: unknown) => postJSON<{ id: string }>("/api/benchmarks/live/custom", value),
  removeSuite: (key: string) => jsonFetch("/api/benchmarks/live/custom/" + encodeURIComponent(key), { method: "DELETE" }),
  benchmarks: () => jsonFetch<BenchmarkPack[]>("/api/benchmarks"),
  evaluateBenchmark: (id: string, body: { scenario?: string; records?: unknown[] }) =>
    jsonFetch<BenchmarkReport>(`/api/benchmarks/${encodeURIComponent(id)}/evaluate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  scenarios: () => jsonFetch<Scenario[]>("/api/scenarios"),
  scenario: (id: string) => jsonFetch<ScenarioDetail>(`/api/scenarios/${id}`),
  createScenario: (body: Record<string, unknown>) =>
    jsonFetch<Scenario>("/api/scenarios", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteScenario: (id: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/scenarios/${id}`, { method: "DELETE" }),
  scenarioPacks: () => jsonFetch<ScenarioPack[]>("/api/scenario-packs"),
  importPack: (id: string) =>
    jsonFetch<{ imported: number; skipped: number; pack_id: string }>(
      `/api/scenario-packs/${id}/import`,
      { method: "POST" },
    ),
  example: (id: string) => jsonFetch<Record<string, unknown>>(`/api/example/${id}`),
  readTrace: (value: { text?: string; trace?: unknown; name?: string }) => postJSON<import("@/lib/traceInput").TraceReading>("/api/trace/read", value),
  analyze: (payload: AnalyzePayload) =>
    jsonFetch<Report>("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  async report(fmt: "json" | "html" | "markdown", payload: AnalyzePayload): Promise<string> {
    const res = await fetch(`/api/report/${fmt}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
    if (res.status === 401) { window.dispatchEvent(new Event(UNAUTHORIZED_EVENT)); throw new Error("Unauthorized") }
    if (!res.ok) throw new Error(await res.text())
    return res.text()
  },
  async render(fmt: "json" | "html" | "markdown", report: Report): Promise<string> {
    const res = await fetch(`/api/render/${fmt}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ report }),
    })
    if (res.status === 401) { window.dispatchEvent(new Event(UNAUTHORIZED_EVENT)); throw new Error("Unauthorized") }
    if (!res.ok) throw new Error(await res.text())
    return res.text()
  },
  meta: () => jsonFetch<Meta>("/api/meta"),

  // auth
  me: () => jsonFetch<User>("/api/auth/me"),
  register: (body: { email: string; password: string; name?: string; accept_terms?: boolean }) =>
    jsonFetch<User>("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  login: (body: { email: string; password: string }) =>
    jsonFetch<User>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  logout: () => jsonFetch<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  updateMe: (body: { name?: string }) =>
    jsonFetch<User>("/api/auth/me", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  changePassword: (body: { current_password: string; new_password: string }) =>
    jsonFetch<{ ok: boolean }>("/api/auth/change-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteAccount: (body: { password: string }) =>
    jsonFetch<{ deleted: boolean }>("/api/auth/delete-account", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  // platform
  stats: () => jsonFetch<Stats>("/api/stats"),
  overview: () => jsonFetch<Overview>("/api/overview"),
  projects: () => jsonFetch<Project[]>("/api/projects"),
  project: (id: string) => jsonFetch<Project>(`/api/projects/${id}`),
  createProject: (body: Partial<Project> & { name: string }) =>
    jsonFetch<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateProject: (id: string, body: Record<string, unknown>) =>
    jsonFetch<Project>(`/api/projects/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  deleteProject: (id: string) => jsonFetch<{ deleted: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),
  connect: (id: string) => jsonFetch<ConnectInfo>(`/api/projects/${id}/connect`),
  generateApiKey: (id: string) =>
    jsonFetch<{ api_key: string; project_id: string }>(`/api/projects/${id}/api-key`, { method: "POST" }),
  getApiKey: (id: string) =>
    jsonFetch<{ api_key: string | null; project_id: string; has_key: boolean }>(`/api/projects/${id}/api-key`),
  agents: (id: string) => jsonFetch<Agent[]>(`/api/projects/${id}/agents`),
  model: (id: string) => jsonFetch<ProjectModel>(`/api/projects/${id}/model`),
  addAgent: (id: string, body: Record<string, unknown>) =>
    jsonFetch<Project>(`/api/projects/${id}/agents`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  updateAgent: (id: string, aid: string, body: Record<string, unknown>) =>
    jsonFetch<Project>(`/api/projects/${id}/agents/${aid}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  removeAgent: (id: string, aid: string) =>
    jsonFetch<Project>(`/api/projects/${id}/agents/${aid}`, { method: "DELETE" }),
  projectRuns: (id: string) => jsonFetch<RunSummary[]>(`/api/projects/${id}/runs`),
  history: (id: string, limit = 100) =>
    jsonFetch<RunHistory>(`/api/projects/${id}/history?limit=${limit}`),
  compareRuns: (id: string, a: string, b: string) =>
    jsonFetch<RunComparison>(
      `/api/projects/${id}/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
    ),
  createRun: (id: string, body: AnalyzePayload & { source?: string; label?: string }) =>
    jsonFetch<Run>(`/api/projects/${id}/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  executeAgent: (id: string, body: { scenario_id: string; mode?: "live" | "scripted"; label?: string }) =>
    jsonFetch<Run>(`/api/projects/${id}/execute`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  run: (id: string) => jsonFetch<Run>(`/api/runs/${id}`),
  runsPage: (q: RunQuery) => jsonFetch<RunPage>(`/api/runs${runQueryString(q)}`),
  async exportRuns(q: RunQuery, format: "csv" | "json"): Promise<{ body: string; total: number; exported: number }> {
    const filters: Record<string, unknown> = { ...q, format }
    delete filters.limit
    delete filters.offset
    const res = await fetch(`/api/runs/export${runQueryString(filters as RunQuery)}`)
    if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT))
    if (!res.ok) {
      let detail = res.statusText
      try {
        detail = (await res.json()).detail ?? detail
      } catch {
        /* ignore */
      }
      throw new ApiError(res.status, detail)
    }
    return {
      body: await res.text(),
      total: Number(res.headers.get("X-Total-Count") ?? 0),
      exported: Number(res.headers.get("X-Exported-Count") ?? 0),
    }
  },
  triage: (runId: string) => jsonFetch<TriageView>(`/api/runs/${encodeURIComponent(runId)}/triage`),
  setTriage: (
    runId: string,
    body: { finding_ids: string[]; state: TriageStateOrNone; rationale?: string; expires_on?: string | null },
  ) =>
    jsonFetch<TriageView>(`/api/runs/${encodeURIComponent(runId)}/triage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  triageHistory: (runId: string, findingId: string) =>
    jsonFetch<TriageHistory>(
      `/api/runs/${encodeURIComponent(runId)}/triage/history?finding_id=${encodeURIComponent(findingId)}`,
    ),
  session: () => jsonFetch<{ authenticated: boolean; user: User | null }>("/api/auth/session"),
  deleteRun: (id: string) => jsonFetch<{ deleted: boolean }>(`/api/runs/${id}`, { method: "DELETE" }),
  leaderboard: () => jsonFetch<{ entries: LeaderboardEntry[] }>("/api/leaderboard"),
  compare: (a: string, b: string) =>
    jsonFetch<{ a: Run; b: Run; dominance: "a" | "b" | "neither"; comparable?: boolean; reason?: string }>("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ a, b }),
    }),
  runRedTeam: (projectId: string, payload: RedTeamPayload) =>
    jsonFetch<RedTeamResult>(`/api/projects/${projectId}/redteam`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  redTeamCatalog: () => jsonFetch<RedTeamCatalog>("/api/redteam/catalog"),

  // agent card & code scans (agent-first layer)
  agentCard: (id: string) =>
    jsonFetch<{ project_id: string; agent_card: AgentCardData | null }>(`/api/projects/${id}/agent-card`),
  saveAgentCard: (id: string, card: AgentCardData) =>
    jsonFetch<{ project_id: string; agent_card: AgentCardData }>(`/api/projects/${id}/agent-card`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ agent_card: card }),
    }),
  deleteAgentCard: (id: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/projects/${id}/agent-card`, { method: "DELETE" }),
  fetchAgentCard: (id: string, url: string) =>
    jsonFetch<{ project_id: string; agent_card: AgentCardData }>(`/api/projects/${id}/agent-card/fetch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  runCodeScan: (id: string, payload: Record<string, unknown>) =>
    jsonFetch<CodeScanDetail>(`/api/projects/${id}/code-scan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  codeScans: (id: string) => jsonFetch<CodeScanSummary[]>(`/api/projects/${id}/code-scans`),
  codeScan: (sid: string) => jsonFetch<CodeScanDetail>(`/api/code-scans/${sid}`),

  // admin console
  adminOverview: () => jsonFetch<AdminOverview>("/api/admin/overview"),
  adminUsers: () => jsonFetch<AdminUser[]>("/api/admin/users"),
  adminUpdateUser: (uid: string, body: { is_admin?: boolean; disabled?: boolean }) =>
    jsonFetch<AdminUser>(`/api/admin/users/${uid}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  adminDeleteUser: (uid: string) =>
    jsonFetch<{ deleted: boolean }>(`/api/admin/users/${uid}`, { method: "DELETE" }),
  adminUser: (uid: string) => jsonFetch<AdminUserDetail>(`/api/admin/users/${encodeURIComponent(uid)}`),
  adminSignOutUser: (uid: string) =>
    jsonFetch<{ ended: number }>(`/api/admin/users/${encodeURIComponent(uid)}/sign-out`, { method: "POST" }),
  adminRuns: (q: AdminRunQuery) =>
    jsonFetch<{ items: AdminRun[]; total: number }>(`/api/admin/runs${runQueryString(q as RunQuery)}`),
  adminEngines: () => jsonFetch<EnginePool>("/api/admin/engines", { cache: "no-store" }),
  adminEngineAction: (id: string, action: EngineAction, limits?: WorkerLimits) =>
    jsonFetch<{ ok: boolean }>(`/api/admin/engines/${encodeURIComponent(id)}/${action}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(limits ?? {}),
    }),
  adminSystem: () => jsonFetch<AdminSystem>("/api/admin/system"),
  adminAuditLog: () => jsonFetch<AuditLogEntry[]>("/api/admin/audit-log?limit=5000"),
  adminUsage: (days = 14) => jsonFetch<AdminUsage>(`/api/admin/usage?days=${days}`),
}
