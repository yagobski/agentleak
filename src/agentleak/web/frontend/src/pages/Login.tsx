// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useState } from "react"
import { Link, useLocation, useNavigate, type Location } from "react-router-dom"
import { Eye, EyeOff, Loader2 } from "lucide-react"
import { toast } from "sonner"
import { ApiError } from "@/lib/api"
import { useAuth } from "@/lib/auth"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Brand, ThemeSwitch, usePageMeta } from "@/features/SiteChrome"
import { afterSignUpPath, extensionLinks, passwordResetLink, useMeta } from "@/lib/meta"
import type { SignInOption } from "@/lib/api"

// The AgentLeak mark, rasterised from the logo's own outline so the shield
// closes to its point instead of stopping short. The three cuts are the three
// internal channels the audit reads, which is what the caption underneath
// names. 48 columns by 32 rows: the ratio that keeps it square in a monospace
// cell, which is 0.6em wide and 1em tall.
const SHIELD = [
  "                       :#@#:",
  "                    :#@@@@@@@#:",
  "                :=@@@@@@@@@@@@@@#=.",
  "           .:=@@@@@@@@@@@@@@@@@@@@@@#=:.",
  "      .:=#@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@#=:.",
  "   :@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@:",
  "   #@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@=",
  "   @@@@@@@@@@@@@@@@@@@@@#=@@@@@@@@@@@@@@@@@@@@@@",
  "  .@@@@@@@@@@@@@@@@@@@=.=@@@@@@@@@@@@@@@@@@@@@@@",
  "  .@@@@@@@@@@@@@@@@=. =@@@@@@@@@@@@@#:@@@@@@@@@@",
  "  .@@@@@@@@@@@@#:. .=@@@@@@@@@@@@@#.:@@@@@@@@@@@",
  "   @@@@@@@@#=.   .#@@@@@@@@@@@@@=  #@@@@@@@@@@@@",
  "    ::::.     .=@@@@@@@@@@@@@@:  :@@@@@@@@@@@@@@",
  "           .=@@@@@@@@@@@@@@#.  .#@@@@@@@@@@@@@@#",
  "       .:#@@@@@@@@@@@@@@@=   .#@@@@@@@@@@@@@@@@=",
  "..::=#@@@@@@@@@@@@@@@@=.   .#@@@@@@@@@@@@@@@@@@.",
  " =@@@@@@@@@@@@@@@@@=.    .#@@@@@@@@@@@@@@@@@@@@",
  "   =@@@@@@@@@@@@=.     :@@@@@@@@@@@@@@@@@@@@@@=",
  "    :@@@@@@@#:.     :#@@@@@@@@@@@@#@@@@@@@@@@@",
  "     .===:.      .=@@@@@@@@@@@@@#.#@@@@@@@@@@=",
  "              .=@@@@@@@@@@@@@@=. #@@@@@@@@@@@",
  "          .:#@@@@@@@@@@@@@@@:  .@@@@@@@@@@@@:",
  "    .::=#@@@@@@@@@@@@@@@@=.   =@@@@@@@@@@@@=",
  "     :#@@@@@@@@@@@@@@@#:    =@@@@@@@@@@@@@#",
  "        =@@@@@@@@@@=:    .=@@@@@@@@@@@@@@#",
  "          :###==:.     :#@@@@@@@@@@@@@@@#",
  "                    .=@@@@@@@@@@@@@@@@@:",
  "                 :=@@@@@@@@@@@@@@@@@@#.",
  "            :=#@@@@@@@@@@@@@@@@@@@@@:",
  "             ::#@@@@@@@@@@@@@@@@@@:",
  "                 .=#@@@@@@@@@@@=.",
  "                     :=#@@@#:.",
]

export function Login({ initialMode = "login" }: { initialMode?: "login" | "register" }) {
  const { login, register } = useAuth()
  const navigate = useNavigate()
  const from = (useLocation().state as { from?: Location } | null)?.from
  // React Router reuses this component when switching between /register and
  // /login. Derive the mode from the route prop so both links update the form
  // immediately instead of retaining the first mounted page's state.
  const mode = initialMode
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [name, setName] = useState("")
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  // Other ways to sign in, offered by server extensions. Only same-origin
  // paths are shown: the server starts the flow, never a third-party link.
  const meta = useMeta()
  const signInOptions: SignInOption[] = extensionLinks(meta, "sign_in")
  // Documents a new account must accept, when the server names any. The
  // server refuses a sign-up without the box ticked; this only explains why.
  const terms = extensionLinks(meta, "terms")
  const [accepted, setAccepted] = useState(false)
  const resetLink = passwordResetLink(meta)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    try {
      if (mode === "register") {
        await register(email, password, name, accepted)
        const next = afterSignUpPath(meta)
        if (next) {
          // A page the extension serves itself: a full load, not a route.
          window.location.assign(next)
          return
        }
        // A new account starts with the guided setup, not an empty overview.
        navigate("/welcome")
        return
      }
      // The signed-in routes send /login on to the page first asked for.
      await login(email, password)
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Something went wrong. Please try again."
      toast.error(msg)
    } finally {
      setBusy(false)
    }
  }

  const isRegister = mode === "register"
  usePageMeta(
    isRegister ? "Create an AgentLeak account" : "Sign in to AgentLeak",
    isRegister ? "Create your AgentLeak workspace for private, local-first AI agent audits." : "Sign in to your AgentLeak workspace and continue testing AI agent privacy.",
    { noIndex: true },
  )

  return (
    <div className="auth-shell">
      <nav className="auth-nav">
        <Brand siteHome={terms.length > 0} />
        <div className="auth-nav-links">
          <a href={terms.length ? "/docs" : "/api/docs"}>Docs</a>
          <a href="/openapi.json">API</a>
          <ThemeSwitch />
          <Link className="auth-nav-cta" to={isRegister ? "/login" : "/register"} state={{ from }}>
            {isRegister ? "Sign in" : "Create account"}
          </Link>
        </div>
      </nav>

      <main className="auth-stage">
        <section className="auth-mark">
          <pre className="auth-ascii" aria-hidden="true">
            {SHIELD.map((line, i) => (
              <span key={i} style={{ "--row": i } as React.CSSProperties}>{line}</span>
            ))}
          </pre>
          <p className="auth-mark-caption">
            <span>tool calls</span>
            <span>shared memory</span>
            <span>logs</span>
          </p>
        </section>

        <section className="auth-form-panel" aria-labelledby="auth-title">
          <div className="auth-form-inner">
            <h1 className="auth-col-label" id="auth-title">
              {isRegister ? "Create your account" : "Sign in with email"}
            </h1>

            <form className="auth-form" onSubmit={submit}>
              {isRegister && (
                <div className="auth-field">
                  <Label htmlFor="name">Name</Label>
                  <Input id="name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Jane Doe" autoComplete="name" />
                </div>
              )}
              <div className="auth-field">
                <Label htmlFor="email">Email</Label>
                <Input
                  id="email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  autoComplete="email"
                />
              </div>
              <div className="auth-field">
                <Label htmlFor="password">Password</Label>
                <div className="auth-password">
                  <Input
                    id="password"
                    type={showPassword ? "text" : "password"}
                    required
                    minLength={isRegister ? 8 : undefined}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={isRegister ? "At least 8 characters" : "Password"}
                    autoComplete={isRegister ? "new-password" : "current-password"}
                  />
                  <button
                    type="button"
                    className="auth-reveal"
                    onClick={() => setShowPassword((value) => !value)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                  >
                    {showPassword ? <EyeOff /> : <Eye />}
                  </button>
                </div>
              </div>
              {isRegister && terms.length > 0 && (
                <label className="auth-terms">
                  <input type="checkbox" required checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
                  <span>
                    I accept the{" "}
                    {terms.map((t, i) => (
                      <span key={t.href}>
                        {i > 0 && (i === terms.length - 1 ? " and the " : ", the ")}
                        <a href={t.href} target="_blank" rel="noreferrer">{t.label}</a>
                      </span>
                    ))}
                    .
                  </span>
                </label>
              )}
              <Button type="submit" className="auth-submit" disabled={busy}>
                {busy && <Loader2 className="animate-spin" />}
                {isRegister ? "Create account" : "Sign in"}
              </Button>
            </form>

            {signInOptions.length > 0 && (
              <div className="auth-alt" aria-label="Other ways to sign in">
                {signInOptions.map((option) => {
                  // On sign-up, a provider can create the account, so the
                  // terms apply to it too: it starts only once they are ticked.
                  const blocked = isRegister && terms.length > 0 && !accepted
                  const href = isRegister && terms.length > 0
                    ? `${option.href}${option.href.includes("?") ? "&" : "?"}accept_terms=1`
                    : option.href
                  return blocked ? (
                    <span key={option.href} className="auth-alt-link" aria-disabled="true" title="Accept the terms first">{option.label}</span>
                  ) : (
                    <a key={option.href} className="auth-alt-link" href={href}>{option.label}</a>
                  )
                })}
              </div>
            )}

            {!isRegister && resetLink && (
              <p className="auth-switch">
                <a href={resetLink.href}>{resetLink.label}</a>
              </p>
            )}

            <p className="auth-switch">
              {isRegister ? "Already have an account?" : "No account yet?"}{" "}
              <Link to={isRegister ? "/login" : "/register"} state={{ from }}>{isRegister ? "Sign in" : "Create one"}</Link>
            </p>

            <p className="auth-agent-note">
              Building an agent? It signs in through the{" "}
              <a href={terms.length ? "/docs/agents" : "/openapi.json"}>machine API</a>, no browser session needed.
            </p>
          </div>
        </section>
      </main>
    </div>
  )
}
