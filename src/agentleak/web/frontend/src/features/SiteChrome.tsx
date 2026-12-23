// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect } from "react"
import { Link } from "react-router-dom"
export { ThemeToggle as ThemeSwitch } from "./ThemeToggle"
import { AgentLeakLogo } from "@/features/AgentLeakLogo"

export const PAPER_URL = "https://arxiv.org/abs/2602.11510"
export const REPO_URL = "https://github.com/yagobski/agentleak"
export const SITE_URL = "https://www.agentleak.org"

type PageMetaOptions = {
  noIndex?: boolean
  type?: "website" | "article"
  structuredData?: Record<string, unknown>
}

/** Canonical, social and crawler metadata for each public route. */
// Filled during a server render so the build-time prerender can read the exact
// metadata a page declares for itself. One source of truth: whatever a page
// passes here ends up both in the static HTML and in the client-side updates.
export const ssrMeta: { title: string; description: string; options: PageMetaOptions } = {
  title: "",
  description: "",
  options: {},
}

export function usePageMeta(title: string, description: string, options: PageMetaOptions = {}) {
  if (typeof document === "undefined") {
    ssrMeta.title = title
    ssrMeta.description = description
    ssrMeta.options = options
  }
  const structuredData = options.structuredData ? JSON.stringify(options.structuredData) : ""
  useEffect(() => {
    document.title = title
    const canonicalUrl = `${SITE_URL}${window.location.pathname === "/" ? "/" : window.location.pathname}`
    const setMeta = (attribute: "name" | "property", key: string, content: string) => {
      let element = document.head.querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)
      if (!element) {
        element = document.createElement("meta")
        element.setAttribute(attribute, key)
        document.head.appendChild(element)
      }
      element.content = content
    }
    setMeta("name", "description", description)
    setMeta("name", "robots", options.noIndex ? "noindex, nofollow" : "index, follow, max-image-preview:large")
    setMeta("property", "og:title", title)
    setMeta("property", "og:description", description)
    setMeta("property", "og:type", options.type ?? "website")
    setMeta("property", "og:url", canonicalUrl)
    setMeta("property", "og:site_name", "AgentLeak")
    setMeta("property", "og:locale", "en_US")
    setMeta("name", "twitter:card", "summary_large_image")
    setMeta("property", "og:image", `${SITE_URL}/og.png`)
    setMeta("name", "twitter:image", `${SITE_URL}/og.png`)
    setMeta("name", "twitter:title", title)
    setMeta("name", "twitter:description", description)

    let canonical = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]')
    if (!canonical) {
      canonical = document.createElement("link")
      canonical.rel = "canonical"
      document.head.appendChild(canonical)
    }
    canonical.href = canonicalUrl

    const schemaId = "agentleak-page-schema"
    document.getElementById(schemaId)?.remove()
    if (structuredData) {
      const schema = document.createElement("script")
      schema.id = schemaId
      schema.type = "application/ld+json"
      schema.text = structuredData.replace(/</g, "\\u003c")
      document.head.appendChild(schema)
    }
  }, [description, options.noIndex, options.type, structuredData, title])
}

export function Brand({ siteHome = false }: { siteHome?: boolean }) {
  // The router is mounted at /app, so a router link to "/" lands on the app's
  // own root. On a hosted deployment the logo must leave the app for the site
  // home, which a plain anchor does.
  const logo = <AgentLeakLogo className="agentleak-logo-site" label="" />
  return siteHome ? (
    <a href="/" className="cursor-brand" aria-label="AgentLeak home">{logo}</a>
  ) : (
    <Link to="/" className="cursor-brand" aria-label="AgentLeak home">{logo}</Link>
  )
}
