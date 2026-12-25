// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useState, type ReactNode } from "react"
import { toast } from "sonner"
import { api, type AdminUser } from "@/lib/api"
import { ConfirmDialog } from "@/components/ConfirmDialog"
import { plural } from "./shared"

export type AccountAction = "promote" | "demote" | "disable" | "enable" | "sign-out" | "delete"

interface Step {
  title: string
  description: string
  confirm: string
  destructive: boolean
  run: () => Promise<string>
}

function step(user: AdminUser, action: AccountAction): Step {
  const { id, email } = user
  switch (action) {
    case "promote":
      return {
        title: `Make ${email} an admin?`,
        description: "An admin sees every account and its usage, can disable or delete accounts, and has no monthly limit.",
        confirm: "Make admin",
        destructive: false,
        run: () => api.adminUpdateUser(id, { is_admin: true }).then(() => `${email} is now an admin`),
      }
    case "demote":
      return {
        title: `Remove the admin role of ${email}?`,
        description: "The account keeps its projects and runs. It loses this console, and the monthly limit applies to it again.",
        confirm: "Remove admin role",
        destructive: true,
        run: () => api.adminUpdateUser(id, { is_admin: false }).then(() => `${email} is no longer an admin`),
      }
    case "disable":
      return {
        title: `Disable ${email}?`,
        description: "The account is signed out and cannot sign in, and the API keys of its projects stop working. Nothing is deleted, and you can enable it again.",
        confirm: "Disable account",
        destructive: true,
        run: () => api.adminUpdateUser(id, { disabled: true }).then(() => `${email} is disabled`),
      }
    case "enable":
      return {
        title: `Enable ${email}?`,
        description: "The account can sign in again, and the API keys of its projects work again.",
        confirm: "Enable account",
        destructive: false,
        run: () => api.adminUpdateUser(id, { disabled: false }).then(() => `${email} is enabled`),
      }
    case "sign-out":
      return {
        title: `Sign ${email} out everywhere?`,
        description: "Every open session ends. The account can sign in again, and the API keys of its projects keep working.",
        confirm: "Sign out",
        destructive: true,
        run: () => api.adminSignOutUser(id).then((r) => `${email} signed out, ${plural(r.ended, "session")} ended`),
      }
    case "delete":
      return {
        title: `Delete ${email}?`,
        description: `The account, its ${plural(user.project_count, "project")}, ${plural(user.run_count, "run")}, scenarios and triage decisions are removed. This cannot be undone.`,
        confirm: "Delete account",
        destructive: true,
        run: () => api.adminDeleteUser(id).then(() => `${email} is deleted`),
      }
  }
}

/** Ask, then act: every change to an account goes through one dialog. */
export function useAccountActions(onDone: (user: AdminUser, action: AccountAction) => void): {
  ask: (user: AdminUser, action: AccountAction) => void
  dialog: ReactNode
} {
  // Kept while the dialog closes, so its text does not vanish mid-animation.
  const [asked, setAsked] = useState<{ user: AdminUser; action: AccountAction } | null>(null)
  const [open, setOpen] = useState(false)
  const current = asked && step(asked.user, asked.action)
  return {
    ask: (user, action) => {
      setAsked({ user, action })
      setOpen(true)
    },
    dialog: asked && current && (
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={current.title}
        description={current.description}
        confirmLabel={current.confirm}
        destructive={current.destructive}
        typeToConfirm={asked.action === "delete" ? asked.user.email : undefined}
        onConfirm={async () => {
          try {
            toast.success(await current.run())
            onDone(asked.user, asked.action)
          } catch (e) {
            toast.error((e as Error).message)
          }
        }}
      />
    ),
  }
}
