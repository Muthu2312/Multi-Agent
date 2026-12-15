"use client";

import React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  ChevronLeft,
  ChevronRight,
  LogOut,
  Moon,
  Sun,
} from "lucide-react";
import { PRIMARY_NAVIGATION } from "@/components/layout/navigation";
import { BrandLogo } from "@/components/ui/brand-logo";
import { Badge, Button } from "@/components/ui/primitives";
import { authApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";
import { useUIStore } from "@/stores/ui-store";
import { cn } from "@/lib/utils";

const GROUPS = [
  "Core",
  "Build",
  "Knowledge & Tools",
  "Operations",
  "Administration",
] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const user = useAuthStore((s) => s.user);
  const tokens = useAuthStore((s) => s.tokens);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const { theme, toggleTheme, sidebarCollapsed, toggleSidebar, pushToast } = useUIStore();

  const handleLogout = async () => {
    try {
      await authApi.logout(tokens?.refresh_token);
    } catch {
      // Clear local session regardless
    } finally {
      clearAuth();
      pushToast({ title: "Signed out", variant: "info" });
      router.replace("/login");
    }
  };

  return (
    <div className="flex min-h-screen lg:h-screen lg:overflow-hidden bg-[var(--bg)] text-[var(--foreground)]">
      {/* Sidebar */}
      <aside
        className={cn(
          "sticky top-0 flex h-screen flex-col border-r border-[var(--border)] bg-[var(--surface)] transition-all duration-200",
          sidebarCollapsed ? "w-16" : "w-64"
        )}
      >
        <div
          className={cn(
            "flex h-14 items-center border-b border-[var(--border)]",
            sidebarCollapsed ? "justify-center gap-0.5 px-1.5" : "justify-between px-3"
          )}
        >
          {!sidebarCollapsed ? (
            <Link href="/dashboard" className="flex items-center gap-2 font-semibold min-w-0">
              <BrandLogo size="sm" />
              <span className="truncate text-sm tracking-tight">Agentic Ai</span>
            </Link>
          ) : (
            <Link href="/dashboard" title="Agentic Ai">
              <BrandLogo size="sm" />
            </Link>
          )}
          <button
            onClick={toggleSidebar}
            className="shrink-0 rounded-md p-1 text-[var(--muted-foreground)] hover:bg-[var(--surface-muted)] cursor-pointer"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {sidebarCollapsed ? (
              <ChevronRight className="h-3.5 w-3.5" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
        </div>

        <nav className="studio-scroll flex-1 overflow-y-auto px-2 py-3 space-y-4">
          {GROUPS.map((group) => {
            const items = PRIMARY_NAVIGATION.filter((item) => item.group === group);
            return (
              <div key={group}>
                {!sidebarCollapsed ? (
                  <p className="mb-1.5 px-2.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
                    {group}
                  </p>
                ) : null}
                <div className="space-y-0.5">
                  {items.map((item) => {
                    const Icon = item.icon;
                    const active = pathname === item.href;
                    return (
                      <Link
                        key={item.key}
                        href={item.href}
                        title={sidebarCollapsed ? item.label : undefined}
                        className={cn(
                          "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium transition-colors",
                          active
                            ? "bg-blue-600/15 text-blue-400 border border-blue-500/30"
                            : "text-[var(--muted-foreground)] hover:bg-[var(--surface-muted)] hover:text-[var(--foreground)]"
                        )}
                      >
                        <Icon className="h-4 w-4 shrink-0" />
                        {!sidebarCollapsed ? (
                          <span className="truncate">{item.label}</span>
                        ) : null}
                      </Link>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </nav>

        <div className="border-t border-[var(--border)] p-3">
          {!sidebarCollapsed && user ? (
            <div className="mb-2 rounded-lg bg-[var(--surface-muted)] p-2.5">
              <p className="truncate text-xs font-semibold">{user.full_name}</p>
              <p className="truncate text-[11px] text-[var(--muted-foreground)]">{user.email}</p>
              <div className="mt-1.5 flex flex-wrap gap-1">
                <Badge tone="info">{user.tenant_slug}</Badge>
                {user.roles.slice(0, 1).map((role) => (
                  <Badge key={role} tone="neutral">
                    {role}
                  </Badge>
                ))}
              </div>
            </div>
          ) : null}

          <div className="flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="sm"
              className="flex-1 justify-center"
              onClick={toggleTheme}
              aria-label="Toggle theme"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              {!sidebarCollapsed ? (theme === "dark" ? "Light" : "Dark") : null}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="flex-1 justify-center text-red-400 hover:text-red-300"
              onClick={handleLogout}
              aria-label="Sign out"
            >
              <LogOut className="h-4 w-4" />
              {!sidebarCollapsed ? "Logout" : null}
            </Button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex flex-1 flex-col min-w-0 min-h-0">
        <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between border-b border-[var(--border)] bg-[var(--surface)]/80 px-6 backdrop-blur">
          <div className="flex items-center gap-3">
            <h1 className="text-sm font-semibold">
              {PRIMARY_NAVIGATION.find((n) => n.href === pathname)?.label ||
                "Multi-Agent AI Orchestration"}
            </h1>
            <Badge tone="info">Enterprise v2.0 · Phase 6</Badge>
          </div>
          <div className="flex items-center gap-3 text-xs text-[var(--muted-foreground)]">
            {user ? (
              <span>
                Org: <strong className="text-[var(--foreground)]">{user.tenant_name}</strong>
              </span>
            ) : null}
          </div>
        </header>

        <main className="studio-scroll flex-1 min-h-0 overflow-y-auto p-4 lg:p-5 flex flex-col">{children}</main>
      </div>
    </div>
  );
}
