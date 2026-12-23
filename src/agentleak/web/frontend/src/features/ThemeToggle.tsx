// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Check, Monitor, Moon, Sun } from "lucide-react"
import { Button } from "@/components/ui/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"

const choices = [
  { value: "system", label: "System", icon: Monitor },
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
] as const
type Theme = typeof choices[number]["value"]

function savedTheme(): Theme {
  if (typeof window === "undefined") return "dark"
  const saved = localStorage.getItem("agentleak-theme") ?? localStorage.getItem("agentleak-site-theme")
  return saved === "system" || saved === "light" ? saved : "dark"
}

export function applyTheme(theme = savedTheme()) {
  const dark = theme === "dark" || (theme === "system" && !window.matchMedia("(prefers-color-scheme: light)").matches)
  document.documentElement.classList.toggle("dark", dark)
  document.documentElement.setAttribute("data-site-theme", dark ? "dark" : "light")
}

export function ThemeToggle() {
  const [theme, setTheme] = useState(savedTheme)
  useEffect(() => {
    localStorage.setItem("agentleak-theme", theme)
    applyTheme(theme)
    if (theme !== "system") return
    const media = window.matchMedia("(prefers-color-scheme: light)")
    const update = () => applyTheme(theme)
    media.addEventListener("change", update)
    return () => media.removeEventListener("change", update)
  }, [theme])
  const Current = choices.find(c => c.value === theme)!.icon
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="icon" variant="ghost" aria-label={"Color theme, " + theme}><Current /></Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {choices.map(({ value, label, icon: Icon }) => (
          <DropdownMenuItem key={value} onSelect={() => setTheme(value)}>
            <Icon /> {label}
            {theme === value && <><Check className="ml-auto" /><span className="sr-only">Selected</span></>}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
