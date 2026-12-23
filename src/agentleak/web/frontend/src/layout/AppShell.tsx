// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { Fragment, useEffect } from "react"
import { Link, NavLink, Outlet, useLocation } from "react-router-dom"
import { ChevronsUpDown, LogOut, Settings } from "lucide-react"
import { extensionLinks, extensionPages, useMeta } from "@/lib/meta"
import { useAuth } from "@/lib/auth"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { Separator } from "@/components/ui/separator"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar"
import { ThemeToggle } from "@/features/ThemeToggle"
import { cn } from "@/lib/utils"
import { AgentLeakLogo } from "@/features/AgentLeakLogo"
import { ErrorBoundary } from "@/components/ErrorBoundary"
import { CrumbProvider, useCrumbState, useCrumbs, type Crumb } from "./crumbs"
import { groupOf, isCurrent, menuGroups, utilities, type Destination, type NavGroup } from "./navigation"
import { QuickJump } from "./QuickJump"

/** One list of menu entries: router links for app pages, anchors for the rest. */
function MenuLinks({ items }: { items: Destination[] }) {
  const { pathname } = useLocation()
  return (
    <SidebarMenu>
      {items.map(({ to, label, hint, external, newTab, icon: Icon }) => {
        const content = (
          <>
            <Icon aria-hidden />
            <span>{label}</span>
          </>
        )
        return (
          <SidebarMenuItem key={to}>
            <SidebarMenuButton asChild tooltip={label} isActive={!external && isCurrent(pathname, to)}>
              {external ? (
                // A full page load: the extension or the site serves this page, not the app.
                <a href={to} title={hint} {...(newTab ? { target: "_blank", rel: "noreferrer" } : {})}>
                  {content}
                </a>
              ) : (
                <NavLink to={to} end={to === "/"} title={hint}>
                  {content}
                </NavLink>
              )}
            </SidebarMenuButton>
          </SidebarMenuItem>
        )
      })}
    </SidebarMenu>
  )
}

/** Who is signed in, with the two things an account menu always holds. */
function AccountMenu() {
  const { user, logout } = useAuth()
  if (!user) return null
  const name = user.name || user.email
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`Account menu for ${name}`}
          className="account-menu flex w-full items-center gap-2.5 rounded-md p-1.5 text-left hover:bg-sidebar-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:p-0"
        >
          <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-full border border-border text-[12px] font-medium">
            {name.slice(0, 1).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1 group-data-[collapsible=icon]:hidden">
            <span className="block truncate text-[13px] font-medium">{name}</span>
            {user.name && user.email !== user.name && (
              <span className="block truncate text-[11px] text-muted-foreground">{user.email}</span>
            )}
          </span>
          <ChevronsUpDown aria-hidden className="size-3.5 shrink-0 text-muted-foreground group-data-[collapsible=icon]:hidden" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="start" className="w-56">
        <DropdownMenuItem asChild>
          <Link to="/settings">
            <Settings /> Account settings
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void logout()}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

function AppSidebar({ menu, extras }: { menu: NavGroup[]; extras: Destination[] }) {
  const { pathname } = useLocation()
  const { setOpenMobile } = useSidebar()
  const meta = useMeta()
  // On a phone the menu is a sheet over the page: close it once a page is chosen.
  useEffect(() => {
    setOpenMobile(false)
  }, [pathname, setOpenMobile])

  return (
    <Sidebar collapsible="icon" variant="sidebar" className="platform-sidebar">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild tooltip="AgentLeak">
              <Link to="/">
                <div className="platform-brand">
                  <AgentLeakLogo className="agentleak-logo-platform" label="AgentLeak platform" />
                </div>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        <nav aria-label="Main" className="flex flex-1 flex-col">
          {menu.map((group) => (
            <SidebarGroup key={group.label || "home"}>
              {group.label && <SidebarGroupLabel>{group.label}</SidebarGroupLabel>}
              <SidebarGroupContent>
                <MenuLinks items={group.items} />
              </SidebarGroupContent>
            </SidebarGroup>
          ))}
          <SidebarGroup className="mt-auto">
            <SidebarGroupContent>
              <MenuLinks items={extras} />
            </SidebarGroupContent>
          </SidebarGroup>
        </nav>
      </SidebarContent>

      <SidebarFooter>
        <AccountMenu />
        {meta?.version && (
          <p className="px-1.5 text-[11px] text-muted-foreground group-data-[collapsible=icon]:hidden">
            AgentLeak <span className="font-mono">v{meta.version}</span>
          </p>
        )}
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}

function SiteHeader({ menu, extras }: { menu: NavGroup[]; extras: Destination[] }) {
  const trail = useCrumbState()
  const { pathname } = useLocation()
  // A top-level page says which part of the menu it sits in.
  const group = groupOf(pathname, menu)
  const crumbs: Crumb[] = group && trail.length === 1 ? [{ label: group.label }, ...trail] : trail
  return (
    <header className="platform-header sticky top-0 z-10 flex h-[52px] shrink-0 items-center gap-2 border-b border-border">
      <div className="flex w-full min-w-0 items-center gap-2 px-4 lg:px-6">
        <SidebarTrigger className="-ml-1" />
        <Separator orientation="vertical" className="mr-1 h-4" />
        <Breadcrumb className="min-w-0 flex-1">
          <BreadcrumbList className="flex-nowrap">
            {crumbs.map((c, i) => {
              const last = i === crumbs.length - 1
              return (
                <Fragment key={`${i}-${c.label}`}>
                  {i > 0 && <BreadcrumbSeparator className="hidden sm:block" />}
                  <BreadcrumbItem className={cn("min-w-0", !last && "hidden sm:inline-flex")}>
                    {last ? (
                      <BreadcrumbPage className="truncate">{c.label}</BreadcrumbPage>
                    ) : c.to ? (
                      <BreadcrumbLink asChild>
                        <Link to={c.to} className="max-w-[16rem] truncate">
                          {c.label}
                        </Link>
                      </BreadcrumbLink>
                    ) : (
                      <span className="truncate">{c.label}</span>
                    )}
                  </BreadcrumbItem>
                </Fragment>
              )
            })}
          </BreadcrumbList>
        </Breadcrumb>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          <QuickJump menu={menu} extras={extras} />
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}

function Footer() {
  const meta = useMeta()
  const version = meta?.version ?? ""
  return (
    <footer className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-border px-4 py-3 text-[11px] text-muted-foreground lg:px-7">
      <span>
        AgentLeak <span className="font-mono">{version ? `v${version}` : ""}</span>
      </span>
      {meta?.local_mode && <span>Local workspace</span>}
      <a className="underline-offset-2 hover:text-foreground hover:underline" href="/api/docs">
        API reference
      </a>
      <a className="underline-offset-2 hover:text-foreground hover:underline" href="/api/schemas">
        JSON schemas
      </a>
      <span className="ml-auto hidden lg:inline">
        Press <kbd className="rounded border border-border px-1 font-mono">/</kbd> to search the current table
      </span>
    </footer>
  )
}

/** "/" focuses the page's main search field, as in most data tools. */
function useSlashToSearch() {
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return
      const t = e.target as HTMLElement | null
      if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return
      const field = document.querySelector<HTMLInputElement>('[data-shortcut="search"]')
      if (field) {
        e.preventDefault()
        field.focus()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])
}

export function AppShell() {
  const { pathname } = useLocation()
  const { user } = useAuth()
  const meta = useMeta()
  useSlashToSearch()
  // A hosted deployment declares its terms; the public docs then sit beside the app.
  const hosted = extensionLinks(meta, "terms").length > 0
  const pages = extensionPages(meta)
  const menu = menuGroups(pages)
  const extras = utilities(!!user?.is_admin, user ? extensionLinks(meta, "app_links") : [], hosted, pages)
  return (
    <CrumbProvider>
      <SidebarProvider className="platform-shell">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-background focus:px-3 focus:py-2 focus:text-sm focus:ring-2 focus:ring-ring"
        >
          Skip to content
        </a>
        <AppSidebar menu={menu} extras={extras} />
        <SidebarInset className="platform-inset min-w-0">
          <SiteHeader menu={menu} extras={extras} />
          <main id="main" className="platform-content flex min-w-0 flex-1 flex-col p-4 lg:p-7">
            <ErrorBoundary key={pathname}>
              <Outlet />
            </ErrorBoundary>
          </main>
          <Footer />
        </SidebarInset>
      </SidebarProvider>
    </CrumbProvider>
  )
}

export function PageHeader({
  title,
  description,
  actions,
  crumbs,
}: {
  title: string
  description?: React.ReactNode
  actions?: React.ReactNode
  /** Breadcrumb trail; defaults to the title alone. */
  crumbs?: Crumb[]
}) {
  useCrumbs(crumbs ?? [{ label: title }])
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3 border-b border-border pb-4">
      <div className="min-w-0">
        <h1 className="break-words text-[22px] font-medium leading-tight tracking-[-0.01em]">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}
