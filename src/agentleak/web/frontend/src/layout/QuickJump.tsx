// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useRef, useState } from "react"
import { CornerDownLeft, Folder, Search } from "lucide-react"
import { useNavigate } from "react-router-dom"
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { api } from "@/lib/api"
import { search, type Destination, type NavGroup } from "./navigation"

const TITLE = "Search pages and projects"

function shortcutLabel(): string {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl K"
}

function open(item: Destination, navigate: (to: string) => void) {
  if (item.newTab) window.open(item.to, "_blank", "noopener")
  else if (item.external) window.location.assign(item.to)
  else navigate(item.to)
}

/** Ctrl or Cmd + K: jump to any page or project by name. */
export function QuickJump({ menu, extras }: { menu: NavGroup[]; extras: Destination[] }) {
  const [isOpen, setOpen] = useState(false)
  const [query, setQuery] = useState("")
  const [index, setIndex] = useState(0)
  const [projects, setProjects] = useState<Destination[]>([])
  const [failed, setFailed] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!(e.metaKey || e.ctrlKey) || e.altKey || e.key.toLowerCase() !== "k") return
      // Another dialog is in front: leave the keystroke to it.
      if (!isOpen && document.querySelector('[role="dialog"], [role="alertdialog"]')) return
      e.preventDefault()
      setOpen((v) => !v)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [isOpen])

  useEffect(() => {
    if (!isOpen) {
      setQuery("")
      setIndex(0)
      return
    }
    let live = true
    setFailed(false)
    api
      .projects()
      .then((list) => {
        if (live)
          setProjects(list.map((p) => ({ to: `/projects/${p.id}`, label: p.name, icon: Folder, hint: p.description || "Project" })))
      })
      .catch(() => {
        if (live) setFailed(true)
      })
    return () => {
      live = false
    }
  }, [isOpen])

  const pages = [...menu.flatMap((g) => g.items), ...extras]
  const results = search(query, pages, projects)
  const selected = results[index]

  useEffect(() => {
    if (isOpen) document.getElementById(`jump-${index}`)?.scrollIntoView({ block: "nearest" })
  }, [isOpen, index, query])

  function go(item: Destination) {
    setOpen(false)
    open(item, navigate)
  }

  return (
    <Dialog open={isOpen} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <button
          type="button"
          aria-label={TITLE}
          aria-keyshortcuts="Control+K Meta+K"
          className="quick-jump-trigger flex h-8 shrink-0 items-center gap-2 rounded-md border border-border px-2.5 text-[13px] text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:w-56"
        >
          <Search className="size-4 shrink-0" aria-hidden />
          <span className="hidden sm:inline">Search</span>
          <kbd className="ml-auto hidden rounded border border-border px-1.5 font-mono text-[11px] sm:inline">{shortcutLabel()}</kbd>
        </button>
      </DialogTrigger>
      <DialogContent
        className="top-[18%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl"
        aria-describedby={undefined}
        onOpenAutoFocus={(e) => {
          e.preventDefault()
          input.current?.focus()
        }}
      >
        <DialogTitle className="sr-only">{TITLE}</DialogTitle>
        <div className="flex items-center gap-3 border-b border-border px-4 pr-12">
          <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          <input
            ref={input}
            role="combobox"
            aria-label={TITLE}
            aria-autocomplete="list"
            aria-expanded={isOpen}
            aria-controls="jump-results"
            aria-activedescendant={selected ? `jump-${index}` : undefined}
            className="h-12 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            placeholder="Go to a page or a project"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setIndex(0)
            }}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing || !results.length) return
              if (e.key === "Enter" && selected) go(selected)
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault()
                setIndex((index + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length)
              }
            }}
          />
        </div>
        <ul id="jump-results" role="listbox" aria-label="Results" className="max-h-[55dvh] overflow-y-auto p-1.5">
          {results.map((item, i) => (
            <li
              key={item.to}
              role="option"
              id={`jump-${i}`}
              aria-selected={i === index}
              className="flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm aria-selected:bg-muted"
              onMouseMove={() => setIndex(i)}
              onClick={() => go(item)}
            >
              <item.icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="min-w-0 flex-1">
                <span className="block truncate">{item.label}</span>
                <span className="block truncate text-[12px] text-muted-foreground">{item.hint}</span>
              </span>
              {i === index && <CornerDownLeft className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />}
            </li>
          ))}
        </ul>
        {(results.length === 0 || failed) && (
          <p role="status" className="px-4 py-3 text-center text-[13px] text-muted-foreground">
            {failed ? "Projects could not be loaded. Pages are still listed." : "Nothing matches. Try a page or project name."}
          </p>
        )}
      </DialogContent>
    </Dialog>
  )
}
