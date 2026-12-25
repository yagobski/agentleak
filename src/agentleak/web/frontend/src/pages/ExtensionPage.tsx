// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useRef, useState, type MouseEvent } from "react"
import { Loader2 } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { toast } from "sonner"
import type { AppPage } from "@/lib/api"
import { Button } from "@/components/ui/button"
import { PageHeader } from "@/layout/AppShell"

const BASE = "/app"

interface Header {
  title: string
  description?: string
  actions?: { label: string; href: string }[]
}

/** What a page module is handed. Documented in docs/extensions.md: keep both in step. */
export interface ExtensionApp {
  /** The page being shown, as declared: /reports. */
  path: string
  /** Go to another page of the app, without a reload. */
  navigate: (to: string) => void
  setHeader: (header: Header) => void
  notify: (message: string, kind?: "success" | "error") => void
}

interface PageModule {
  mount: (root: HTMLElement, app: ExtensionApp) => void | (() => void) | Promise<void | (() => void)>
}

const styles = new Map<string, Promise<void>>()

/** Load a stylesheet once and keep it: its page may be opened again. */
function loadStyle(href?: string): Promise<void> {
  if (!href) return Promise.resolve()
  let pending = styles.get(href)
  if (!pending) {
    pending = new Promise<void>((resolve, reject) => {
      const link = Object.assign(document.createElement("link"), { rel: "stylesheet", href })
      link.onload = () => resolve()
      link.onerror = () => {
        styles.delete(href)
        link.remove()
        reject(new Error(`Could not load ${href}`))
      }
      document.head.append(link)
    })
    styles.set(href, pending)
  }
  return pending
}

/** The app path of a plain click on a link into the app, or null to let the browser follow it. */
export function appPathOf(anchor: HTMLAnchorElement, origin: string): string | null {
  if (anchor.target || anchor.hasAttribute("download") || anchor.origin !== origin) return null
  if (anchor.pathname !== BASE && !anchor.pathname.startsWith(`${BASE}/`)) return null
  return (anchor.pathname.slice(BASE.length) || "/") + anchor.search + anchor.hash
}

/**
 * A page an extension provides, inside the app's menu, header and theme.
 * `embedded` leaves the header out: the page sits in a tab of another page.
 */
export function ExtensionPage({ page, embedded = false }: { page: AppPage; embedded?: boolean }) {
  const host = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()
  const go = useRef(navigate)
  go.current = navigate
  const [header, setHeader] = useState<Header>({ title: page.label, description: page.description })
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading")

  useEffect(() => {
    let live = true
    let cleanup: void | (() => void)
    const root = document.createElement("div")
    host.current?.append(root)
    setState("loading")
    void (async () => {
      try {
        const [module] = await Promise.all([
          import(/* @vite-ignore */ page.module) as Promise<PageModule>,
          loadStyle(page.style),
        ])
        if (!live) return
        const done = await module.mount(root, {
          path: page.path,
          navigate: (to) => go.current(to),
          setHeader: (next) => live && setHeader(next),
          notify: (message, kind) => (kind === "error" ? toast.error(message) : toast.success(message)),
        })
        if (!live) return done?.()
        cleanup = done
        setState("ready")
      } catch (error) {
        console.error(error)
        if (live) setState("failed")
      }
    })()
    return () => {
      live = false
      cleanup?.()
      root.remove()
    }
  }, [page])

  function onClick(e: MouseEvent) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    const anchor = (e.target as Element).closest("a")
    if (!anchor || anchor.getAttribute("href")?.startsWith("#")) return
    const to = appPathOf(anchor, window.location.origin)
    if (to === null) return
    e.preventDefault()
    navigate(to)
  }

  return (
    <div className="min-w-0">
      {!embedded && <PageHeader
        title={header.title}
        description={header.description}
        crumbs={[{ label: page.label }]}
        actions={
          header.actions?.length ? (
            <>
              {header.actions.map((a) => (
                <Button key={a.href} asChild variant="outline">
                  <a href={a.href}>{a.label}</a>
                </Button>
              ))}
            </>
          ) : undefined
        }
      />}
      {state === "loading" && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 aria-hidden className="size-4 animate-spin" /> Loading {page.label}
        </p>
      )}
      {state === "failed" && (
        <p role="alert" className="text-sm text-muted-foreground">
          This page could not be loaded. Reload to try again.
        </p>
      )}
      <div ref={host} hidden={state !== "ready"} onClick={onClick} />
    </div>
  )
}
