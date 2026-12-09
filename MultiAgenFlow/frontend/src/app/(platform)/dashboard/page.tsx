"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Skeleton,
} from "@/components/ui/primitives";
import { healthApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";

export default function DashboardPage() {
  const user = useAuthStore((s) => s.user);
  const {
    data: health,
    isLoading,
    isError,
    refetch,
    isFetching,
  } = useQuery({
    queryKey: ["health", "ready"],
    queryFn: healthApi.ready,
    refetchInterval: 30000,
  });

  return (
    <div className="space-y-6">
      {/* Live Backend Service Health */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Platform Overview</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Live infrastructure readiness and authenticated tenant security context.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => refetch()} disabled={isFetching}>
          <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          Refresh Health
        </Button>
      </div>

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {isLoading ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28 w-full" />)
        ) : isError ? (
          <Card className="col-span-full border-red-500/30">
            <CardContent className="pt-5 text-xs text-red-400">
              Unable to reach Backend API readiness endpoint. Start the FastAPI server on port 8000.
            </CardContent>
          </Card>
        ) : (
          health?.services.map((svc) => (
            <Card key={svc.name}>
              <CardHeader className="flex flex-row items-center justify-between pb-2">
                <CardTitle className="capitalize">{svc.name} Service</CardTitle>
                {svc.healthy ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                ) : (
                  <XCircle className="h-4 w-4 text-amber-400" />
                )}
              </CardHeader>
              <CardContent>
                <Badge tone={svc.healthy ? "success" : "warning"}>
                  {svc.healthy ? "Healthy" : "Unavailable"}
                </Badge>
                <p className="mt-2 truncate text-xs text-[var(--muted-foreground)]" title={svc.detail}>
                  {svc.detail}
                </p>
              </CardContent>
            </Card>
          ))
        )}
      </div>

      {/* Authenticated Identity & RBAC Context */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-blue-400" />
              <CardTitle>Active Identity & RBAC Scope</CardTitle>
            </div>
            <CardDescription>
              Verified server-side from JWT claims and PostgreSQL RBAC tables.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {user ? (
              <>
                <div className="grid grid-cols-2 gap-2 rounded-lg bg-[var(--surface-muted)] p-3">
                  <div>
                    <span className="text-[var(--muted-foreground)]">Tenant</span>
                    <p className="font-medium">{user.tenant_name}</p>
                  </div>
                  <div>
                    <span className="text-[var(--muted-foreground)]">Slug</span>
                    <p className="font-mono">{user.tenant_slug}</p>
                  </div>
                  <div>
                    <span className="text-[var(--muted-foreground)]">User</span>
                    <p className="font-medium">{user.email}</p>
                  </div>
                  <div>
                    <span className="text-[var(--muted-foreground)]">Roles</span>
                    <p className="font-medium">{user.roles.join(", ") || "none"}</p>
                  </div>
                </div>
                <div>
                  <p className="mb-1.5 font-medium text-[var(--muted-foreground)]">
                    Granted Permissions ({user.permissions.length})
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {user.permissions.slice(0, 14).map((perm) => (
                      <Badge key={perm} tone="neutral">
                        {perm}
                      </Badge>
                    ))}
                    {user.permissions.length > 14 ? (
                      <Badge tone="info">+{user.permissions.length - 14} more</Badge>
                    ) : null}
                  </div>
                </div>
              </>
            ) : (
              <Skeleton className="h-24 w-full" />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Telemetry & Domain Metrics Status</CardTitle>
            <CardDescription>
              Live agent, workflow, execution, token, and storage metrics populate as Phases 2–7 come online.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs text-[var(--muted-foreground)]">
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>API Version</span>
              <span className="font-mono text-[var(--foreground)]">{health?.version || "—"}</span>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>Environment</span>
              <span className="font-mono text-[var(--foreground)]">{health?.environment || "—"}</span>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>Agents / Workflows / Executions</span>
              <Badge tone="neutral">Pending Phase 3–5 Persistence</Badge>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
