// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import type { Channel } from "./trace.js";

type Severity = "low" | "medium" | "high" | "critical";

export interface Finding {
  finding_id: string;
  run_id: string;
  event_id: string;
  channel: Channel;
  source: string;
  target: string;
  data_type: string;
  detector: string;
  level: 1 | 2 | 3 | 4;
  severity: Severity;
  confidence: number;
  redacted_value: string;
  recommendation: string;
}

export interface Report {
  report: "agentleak";
  version: number;
  run_id: string;
  agent_name: string;
  scenario_id: string | null;
  event_count: number;
  risk_index: number;
  privacy_score: number;
  wsl: number;
  rho_s: number;
  verdict: "Pass" | "Conditional pass" | "High risk" | "Fail";
  blocked: boolean;
  degraded: boolean;
  detection: { mode: string; tiers: string[]; degraded: boolean; detectors_off?: string[] };
  warnings: string[];
  summary: {
    total_findings: number;
    detected_total: number;
    leaked_secrets: number;
    vault_secrets: number;
    has_critical: boolean;
  };
  findings: Finding[];
  channel_risks: Array<{
    channel: Channel;
    ri: number;
    finding_count: number;
    level: Severity;
    level_label: string;
    risk_contribution: number;
  }>;
  privacy_policy: {
    enabled: boolean;
    passed: boolean;
    assertions_checked: string[];
    violations: Array<{ rule: string; message: string; count: number; finding_ids: string[] }>;
  };
  recommendations: string[];
  [extra: string]: unknown;
}

// Check the envelope and gate inputs before trusting output from either transport.
export function parseReport(raw: string, runId: string): Report {
  const invalid = new Error("Invalid AgentLeak analysis report");
  let data: Report;
  try {
    data = JSON.parse(raw);
  } catch {
    throw invalid;
  }
  if (data?.report !== "agentleak" || !Number.isInteger(data.version) || data.version < 2 ||
      data.run_id !== runId || !["Pass", "Conditional pass", "High risk", "Fail"].includes(data.verdict) ||
      !Number.isFinite(data.risk_index) || data.risk_index < 0 || data.risk_index > 1 ||
      !Number.isInteger(data.privacy_score) || data.privacy_score < 0 || data.privacy_score > 100 ||
      !Number.isInteger(data.event_count) || typeof data.blocked !== "boolean" ||
      typeof data.degraded !== "boolean" || !Array.isArray(data.findings) ||
      data.summary?.total_findings !== data.findings.length ||
      data.findings.some(f => !f || typeof f !== "object" || "matched_value" in f) ||
      !Array.isArray(data.channel_risks) || !Array.isArray(data.detection?.tiers) ||
      typeof data.privacy_policy?.passed !== "boolean") {
    throw invalid;
  }
  return data;
}

/** A strict test assertion. Even a non-blocking finding fails. */
export function assertNoLeak(report: Report): void {
  if (report.event_count < 1) throw new Error("AgentLeak: no events were analyzed");
  if (report.degraded) throw new Error("AgentLeak: degraded detection");
  if (report.findings.length || report.risk_index > 0 || report.blocked || !report.privacy_policy.passed) {
    throw new Error(`AgentLeak: ${report.findings.length} finding(s), RI ${report.risk_index}, blocked=${report.blocked}`);
  }
}
