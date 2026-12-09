"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CheckCircle2,
  Database,
  FileText,
  FolderKanban,
  HardDrive,
  RefreshCw,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";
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
import { healthApi, metricsApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";

function formatStorage(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function DashboardPage() {
  const user = useAuthStore((s) => s.user);
  const {
    data: health,
    isLoading: healthLoading,
    isError: healthError,
    refetch,
    isFetching,
  } = useQuery({
    queryKey: ["health", "ready"],
    queryFn: healthApi.ready,
    refetchInterval: 30000,
  });

  const { data: metrics, isLoading: metricsLoading } = useQuery({
    queryKey: ["metrics", "dashboard"],
    queryFn: metricsApi.dashboard,
    refetchInterval: 15000,
  });

  const metricCards = metrics
    ? [
        {
          label: "Workspaces & Projects",
          value: `${metrics.workspaces_count} / ${metrics.projects_count}`,
          icon: FolderKanban,
        },
        {
          label: "Uploaded Files",
          value: String(metrics.files_count),
          icon: FileText,
        },
        {
          label: "MinIO Storage Used",
          value: formatStorage(metrics.file_storage_bytes),
          icon: HardDrive,
        },
        {
          label: "Knowledge Bases / Docs",
          value: `${metrics.knowledge_bases_count} / ${metrics.ready_documents_count}`,
          icon: Database,
        },
        {
          label: "Tenant Users",
          value: String(metrics.users_count),
          icon: Users,
        },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Platform Overview</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Live backend metrics, infrastructure readiness, and authenticated tenant context.
          </p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => refetch()} disabled={isFetching}>
          <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
          Refresh Health
        </Button>
      </div>

      {/* Live Backend Platform Counts */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {metricsLoading ? (
          Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-24 w-full" />)
        ) : (
          metricCards.map((card) => {
            const Icon = card.icon;
            return (
              <Card key={card.label}>
                <CardHeader className="flex flex-row items-center justify-between pb-1">
                  <CardDescription>{card.label}</CardDescription>
                  <Icon className="h-4 w-4 text-blue-400" />
                </CardHeader>
                <CardContent>
                  <p className="text-2xl font-semibold tracking-tight">{card.value}</p>
                </CardContent>
              </Card>
            );
          })
        )}
      </div>

      {/* Live Backend Service Health */}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {healthLoading ? (
          Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28 w-full" />)
        ) : healthError ? (
          <Card className="col-span-full border-red-500/30">
            <CardContent className="pt-5 text-xs text-red-400">
              Unable to reach Backend API readiness endpoint.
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
            <CardTitle>Orchestration & Execution Telemetry</CardTitle>
            <CardDescription>
              Live agent & workflow execution counts connect in Phases 3–5.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-xs text-[var(--muted-foreground)]">
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>Registered Agents</span>
              <span className="font-mono text-[var(--foreground)]">
                {metrics?.agents_count ?? 0} (Phase 3)
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>Active Workflows</span>
              <span className="font-mono text-[var(--foreground)]">
                {metrics?.active_workflows_count ?? 0} (Phase 4)
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-[var(--border)] p-3">
              <span>Total / Successful / Failed Executions</span>
              <span className="font-mono text-[var(--foreground)]">
                {metrics?.total_executions_count ?? 0} / {metrics?.successful_executions_count ?? 0} /{" "}
                {metrics?.failed_executions_count ?? 0}
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
