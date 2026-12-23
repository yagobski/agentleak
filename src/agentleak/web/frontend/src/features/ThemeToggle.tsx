// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { Moon, Sun } from "lucide-react"
import { Button } from "@/components/ui/button"
import { useTheme } from "@/lib/theme"

export function ThemeToggle() {
  const { light, choose } = useTheme()
  return (
    <Button variant="ghost" size="icon" onClick={() => choose(light ? "dark" : "light")} aria-label="Toggle theme">
      {light ? <Sun className="size-4" /> : <Moon className="size-4" />}
    </Button>
  )
}
