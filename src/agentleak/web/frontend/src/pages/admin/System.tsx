// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { api } from "@/lib/api"
import { FieldRow, Section } from "@/components/Section"
import { formatStamp } from "@/features/RunsTable"
import { ago, bytes, LoadError, num, Skeleton, useLoad, type TabProps } from "./shared"

const limit = (n: number, unit: string) => (n ? `${n.toLocaleString("en-US")} ${unit}` : "No limit")
const onOff = (v: boolean) => (v ? "On" : "Off")

export function System({ version }: TabProps) {
  const { data: s, error, retry } = useLoad(api.adminSystem, `${version}`)
  if (!s) return error ? <LoadError error={error} retry={retry} /> : <Skeleton />
  const { storage, limits } = s
  const low = storage.disk_free_bytes != null && storage.disk_total_bytes ? storage.disk_free_bytes / storage.disk_total_bytes < 0.1 : false
  return (
    <div className="grid min-w-0 gap-5 xl:grid-cols-2 xl:items-start">
      <div className="xl:col-span-2 empty:hidden"><LoadError error={error} retry={retry} /></div>
      <div className="grid min-w-0 gap-5">
        <Section title="Server">
          <FieldRow label="AgentLeak">{s.version}</FieldRow>
          {s.extensions.map((e) => <FieldRow key={e.name} label={`Extension “${e.name}”`}>{e.version || "version not given"}</FieldRow>)}
          <FieldRow label="Python">{s.python}</FieldRow>
          <FieldRow label="Started">{formatStamp(s.started_at)} ({ago(s.started_at)})</FieldRow>
          <FieldRow label="Open sessions">{num(storage.active_sessions)}</FieldRow>
        </Section>
        <Section title="Storage">
          <FieldRow label="Database size">{bytes(storage.bytes)}</FieldRow>
          <FieldRow label="Database file"><code className="break-all font-mono text-[13px]">{storage.path}</code></FieldRow>
          <FieldRow label="Free disk space">
            <span className={low ? "font-medium text-sev-l4" : undefined}>
              {bytes(storage.disk_free_bytes)} of {bytes(storage.disk_total_bytes)}
              {low && ", less than 10% left"}
            </span>
          </FieldRow>
        </Section>
      </div>
      <Section title="Limits" description="Set by environment variables on the server and read at start-up.">
        <FieldRow label="Public mode" help="AGENTLEAK_PUBLIC_MODE">{onOff(limits.public_mode)}</FieldRow>
        <FieldRow label="Free monthly quota" help="AGENTLEAK_FREE_MONTHLY_QUOTA">{limit(limits.free_monthly_quota, "metered actions per account")}</FieldRow>
        <FieldRow label="Sign-ups per address" help="AGENTLEAK_REGISTER_IP_LIMIT">{limit(limits.register_per_ip_hour, "per hour")}</FieldRow>
        <FieldRow label="Requests per address" help="AGENTLEAK_IP_RATE_LIMIT">{limit(limits.global_ip_per_minute, "per minute")}</FieldRow>
        <FieldRow label="Users bring their model key" help="AGENTLEAK_FORCE_BYOK">{onOff(limits.force_byok)}</FieldRow>
        <FieldRow label="HTTPS-only session cookie" help="AGENTLEAK_COOKIE_SECURE">{onOff(limits.cookie_secure)}</FieldRow>
      </Section>
    </div>
  )
}
