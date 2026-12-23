// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import React from "react"
import ReactDOM from "react-dom/client"
import { BrowserRouter, Navigate, Route, Routes, useLocation, type Location } from "react-router-dom"
import "@fontsource-variable/hanken-grotesk"
import "@fontsource/jetbrains-mono/400.css"
import "@fontsource/jetbrains-mono/500.css"
import "@fontsource/jetbrains-mono/600.css"
import "./index.css"
import { Loader2 } from "lucide-react"
import { TooltipProvider } from "./components/ui/tooltip"
import { Toaster } from "./components/ui/sonner"
import { AuthProvider, useAuth } from "./lib/auth"
import { useExtensionPages } from "./lib/meta"
import { applyTheme, THEME_KEY } from "./lib/theme"
import { AppShell } from "./layout/AppShell"
import { Admin } from "./pages/Admin"
import { Analyze } from "./pages/Analyze"
import { Compare } from "./pages/Compare"
import { Dashboard } from "./pages/Dashboard"
import { Playground } from "./pages/Playground"
import { ProjectDetail } from "./pages/ProjectDetail"
import { Projects } from "./pages/Projects"
import { RunView } from "./pages/RunView"
import { Runs } from "./pages/Runs"
import { Benchmarks } from "./pages/Benchmarks"
import { Scenarios } from "./pages/Scenarios"
import { ExtensionPage } from "./pages/ExtensionPage"
import { Login } from "./pages/Login"
import { Settings } from "./pages/Settings"
import { Welcome } from "./pages/Welcome"

// Apply the saved theme before first paint. Dark is the default so the
// product matches the marketing site; one-time migration flips accounts the
// old "warm light" migration had pinned to light.
// Guarded because this module is also imported by the build-time prerender.
// Testing `window` rather than `localStorage`: Node defines a global
// localStorage that throws on use, so a typeof check on it passes and then
// blows up at the first getItem.
if (typeof window !== "undefined") {
  if (!localStorage.getItem("agentleak-dark-ui-v1")) {
    // "system" was always the reader's own choice; "light" may be the old default.
    if (localStorage.getItem(THEME_KEY) !== "system") localStorage.setItem(THEME_KEY, "dark")
    localStorage.setItem("agentleak-dark-ui-v1", "1")
  }
  applyTheme()
}

function ScrollToRoute() {
  const { hash, pathname } = useLocation()
  React.useEffect(() => {
    let frame = 0
    let observer: MutationObserver | undefined
    let timeout = 0
    const scrollToHash = () => {
      const target = document.getElementById(hash.slice(1))
      if (!target) return false
      window.scrollTo({
        // A section under the sticky header sets scroll-margin-top to stay visible.
        top: target.getBoundingClientRect().top + window.scrollY - (parseFloat(getComputedStyle(target).scrollMarginTop) || 0),
        left: 0,
        behavior: "auto",
      })
      return true
    }
    frame = window.requestAnimationFrame(() => {
      if (!hash) {
        window.scrollTo({ top: 0, left: 0, behavior: "auto" })
        return
      }
      if (scrollToHash()) return
      observer = new MutationObserver(() => {
        if (!scrollToHash()) return
        observer?.disconnect()
        window.clearTimeout(timeout)
      })
      observer.observe(document.body, { childList: true, subtree: true })
      timeout = window.setTimeout(() => observer?.disconnect(), 3000)
    })
    return () => {
      window.cancelAnimationFrame(frame)
      window.clearTimeout(timeout)
      observer?.disconnect()
    }
  }, [hash, pathname])
  return null
}

function Waiting() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background text-muted-foreground">
      <Loader2 className="size-5 animate-spin" />
    </div>
  )
}

function AppRoutes() {
  const { user, loading } = useAuth()
  const { pages, settled } = useExtensionPages()
  const location = useLocation()
  // Someone who opens a link signed out comes back to it once signed in. After
  // a sign-out there is no such page: the next account may not have it.
  const signedIn = React.useRef(false)
  if (user) signedIn.current = true

  if (loading) return <Waiting />

  if (!user) {
    // Marketing and docs are served by the site repository; a logged-out
    // visitor here only has a reason to sign in.
    return (
      <Routes>
        <Route path="/login" element={<Login initialMode="login" />} />
        <Route path="/register" element={<Login initialMode="register" />} />
        <Route path="*" element={<Navigate to="/login" replace state={signedIn.current ? null : { from: location }} />} />
      </Routes>
    )
  }

  return (
    <Routes>
      {/* The guided first run takes the whole screen, outside the sidebar. */}
      <Route path="welcome" element={<Welcome />} />
      {/* The sign-in form only signs in: this route then decides where to go, once. */}
      <Route path="login" element={<Navigate to={(location.state as { from?: Location } | null)?.from ?? "/"} replace />} />
      <Route element={<AppShell />}>
        <Route index element={<Dashboard />} />
        <Route path="projects" element={<Projects />} />
        <Route path="projects/:id" element={<ProjectDetail />} />
        <Route path="analyze" element={<Analyze />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:id" element={<RunView />} />
        <Route path="compare" element={<Compare />} />
        <Route path="playground" element={<Playground />} />
        <Route path="benchmarks" element={<Benchmarks />} />
        <Route path="scenarios" element={<Scenarios />} />
        <Route path="settings" element={<Settings />} />
        {user.is_admin && <Route path="admin" element={<Admin />} />}
        {pages.map((page) => (
          <Route key={page.path} path={page.path.slice(1)} element={<ExtensionPage key={page.path} page={page} />} />
        ))}
        {/* Until the server says which pages it adds, an unknown path may be one of them. */}
        <Route path="*" element={settled ? <Navigate to="/" replace /> : null} />
      </Route>
    </Routes>
  )
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <TooltipProvider delayDuration={200}>
      {/* The product lives under /app; www.agentleak.org serves the public site
          at the root. Keeping the basename here means every link, redirect and
          route in the app is relative to it. */}
      <BrowserRouter basename="/app">
        <ScrollToRoute />
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
      <Toaster />
    </TooltipProvider>
  </React.StrictMode>
)
