// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"

export type Theme = "system" | "light" | "dark"

/** One choice for the sign-in page, the app and the site served beside it. */
export const THEME_KEY = "agentleak-theme"

/** Dark is the default; "system" follows the reader's device. */
export function isLight(theme: string | null, deviceIsLight: boolean): boolean {
  return theme === "light" || (theme === "system" && deviceIsLight)
}

const device = () => window.matchMedia("(prefers-color-scheme: light)")

function readTheme(): Theme {
  const saved = localStorage.getItem(THEME_KEY)
  return saved === "light" || saved === "system" ? saved : "dark"
}

/** The app's pages read the "dark" class, the signed-out ones the attribute: set both. */
export function applyTheme(theme: Theme = readTheme()): boolean {
  const light = isLight(theme, device().matches)
  const root = document.documentElement
  root.classList.toggle("dark", !light)
  if (light) root.setAttribute("data-site-theme", "light")
  else root.removeAttribute("data-site-theme")
  return light
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(readTheme)
  const [light, setLight] = useState(() => isLight(theme, device().matches))
  useEffect(() => {
    const apply = () => setLight(applyTheme(theme))
    apply()
    const media = device()
    media.addEventListener("change", apply)
    return () => media.removeEventListener("change", apply)
  }, [theme])
  return {
    theme,
    light,
    choose: (next: Theme) => {
      localStorage.setItem(THEME_KEY, next)
      setTheme(next)
    },
  }
}
