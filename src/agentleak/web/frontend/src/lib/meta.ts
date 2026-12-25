// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { api, type AppLink, type AppPage, type Meta, type SignInOption } from "./api"

const samePath = (v: unknown): v is string =>
  typeof v === "string" && v.startsWith("/") && !v.startsWith("//") && !v.includes("\\")

/**
 * Links an extension asks the app to show. Only a same-origin path is kept:
 * the server it runs on serves the page, never a third-party address.
 */
export function sameOriginLinks<T extends AppLink | SignInOption>(links: readonly unknown[]): T[] {
  return links.filter(
    (o): o is T =>
      !!o &&
      samePath((o as T).href) &&
      typeof (o as T).label === "string" &&
      (o as T).label.trim() !== "",
  )
}

export function extensionLinks(meta: Meta | null, key: "sign_in" | "app_links" | "terms"): AppLink[] {
  return sameOriginLinks<AppLink>((meta?.extensions ?? []).flatMap((ext) => (Array.isArray(ext[key]) ? ext[key]! : [])))
}

/**
 * Pages extensions add to the app. The module runs with the app's own rights,
 * so only a file this server serves is ever loaded.
 */
export function extensionPages(meta: Meta | null): AppPage[] {
  return (meta?.extensions ?? [])
    .flatMap((ext) => (Array.isArray(ext.app_pages) ? ext.app_pages : []))
    .filter(
      (p) =>
        !!p &&
        typeof p.label === "string" &&
        p.label.trim() !== "" &&
        /^\/[a-z0-9-]+$/.test(p.path) &&
        samePath(p.module) &&
        (!p.style || samePath(p.style)),
    )
}

/** The section name that makes an extension page a tab of the admin console. */
const ADMIN_SECTION = "Administration"
export const adminPages = (meta: Meta | null): AppPage[] => extensionPages(meta).filter((p) => p.section === ADMIN_SECTION)
/** Extension pages every account sees: the menu and the app's routes. */
export const menuPages = (meta: Meta | null): AppPage[] => extensionPages(meta).filter((p) => p.section !== ADMIN_SECTION)

// /api/meta is static for the life of the server process: fetch it once and
// share the promise, instead of every page re-requesting it.
let pending: Promise<Meta> | null = null

export function loadMeta(): Promise<Meta> {
  if (!pending) {
    pending = api.meta().catch((error) => {
      pending = null
      throw error
    })
  }
  return pending
}

export function useMeta(): Meta | null {
  const [meta, setMeta] = useState<Meta | null>(null)
  useEffect(() => {
    let live = true
    loadMeta().then((m) => live && setMeta(m)).catch(() => {})
    return () => {
      live = false
    }
  }, [])
  return meta
}

/** Extension pages, and whether the server has answered: until then a path may still turn out to be one. */
export function useExtensionPages(): { pages: AppPage[]; settled: boolean } {
  const [state, setState] = useState<{ pages: AppPage[]; settled: boolean }>({ pages: [], settled: false })
  useEffect(() => {
    let live = true
    loadMeta()
      .then((m) => live && setState({ pages: menuPages(m), settled: true }))
      .catch(() => live && setState({ pages: [], settled: true }))
    return () => {
      live = false
    }
  }, [])
  return state
}

// Fallbacks for a server older than the source/emission split in /api/meta.
// They mirror agentrisk.BASELINE_CHANNELS; the live value always wins.
const FALLBACK_CHANNELS = [
  "user_input",
  "final_output",
  "inter_agent_message",
  "shared_memory",
  "tool_call",
  "tool_response",
  "log",
  "generated_file",
]
const FALLBACK_SOURCES = ["user_input", "tool_response"]

export interface ChannelSplit {
  all: string[]
  sources: string[]
  emissions: string[]
  isSource: (channel: string) => boolean
}

export function channelSplit(meta: Meta | null): ChannelSplit {
  const all = meta?.channels?.length ? meta.channels : FALLBACK_CHANNELS
  const sources = meta?.source_channels ?? FALLBACK_SOURCES
  const emissions = meta?.emission_channels ?? all.filter((c) => !sources.includes(c))
  const set = new Set(sources)
  return { all, sources, emissions, isSource: (c) => set.has(c) }
}

/** The first password-reset link an extension offers, if any. */
export function passwordResetLink(meta: Meta | null): AppLink | null {
  const links = sameOriginLinks<AppLink>((meta?.extensions ?? []).map((ext) => ext.password_reset).filter(Boolean))
  return links[0] ?? null
}

/** Where to go after a sign-up, when an extension asks for a page of its own. */
export function afterSignUpPath(meta: Meta | null): string | null {
  for (const ext of meta?.extensions ?? []) {
    const path = ext.after_sign_up
    if (sameOriginLinks<AppLink>([{ label: "x", href: path }]).length) return path as string
  }
  return null
}
