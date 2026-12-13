"use client";

import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  History,
  RotateCw,
  Search,
  ShieldAlert,
} from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Input,
  Skeleton,
} from "@/components/ui/primitives";
import { useProjectScope } from "@/hooks/use-project-scope";
import { ApiClientError, executionsApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

export default function ExecutionHistoryPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeProjectId } = useProjectScope();

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [allowSideEffects, setAllowSideEffects] = useState(false);

  const execsQuery = useQuery({
    queryKey: ["execution-history", activeProjectId],
    queryFn: () => executionsApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
  });

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (execsQuery.data || []).filter((ex) => {
      if (statusFilter !== "all" && ex.status !== statusFilter) return false;
      if (!q) return true;
      return (
        ex.id.toLowerCase().includes(q) ||
        ex.correlation_id.toLowerCase().includes(q) ||
        ex.status.toLowerCase().includes(q)
      );
    });
  }, [execsQuery.data, search, statusFilter]);

  const selected =
    filtered.find((e) => e.id === selectedId) || filtered[0] || null;

  const replayMut = useMutation({
    mutationFn: ({ id, sideEffects }: { id: string; sideEffects: boolean }) =>
      executionsApi.replay(id, { allow_side_effects: sideEffects }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["execution-history"] });
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      setSelectedId(res.id);
      pushToast({
        title: `Replayed execution (${res.status})`,
        description: `New correlation ID: ${res.correlation_id}`,
        variant: "success",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Replay failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const handleDownloadReport = async (executionId: string, format: "md" | "json") => {
    try {
      const data = await executionsApi.report(executionId);
      const content =
        format === "md" ? data.markdown : JSON.stringify(data.execution, null, 2);
      const mime = format === "md" ? "text/markdown" : "application/json";
      const blob = new Blob([content], { type: mime });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `execution-${executionId.slice(0, 8)}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      pushToast({ title: `Downloaded ${format.toUpperCase()} report`, variant: "success" });
    } catch (err) {
      pushToast({
        title: "Report download failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Execution History & Replay Archive</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Search historical workflow executions, inspect checkpoints, download reports, and safely replay with side-effect controls.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted-foreground)]" />
            <Input
              className="w-56 pl-8"
              placeholder="Filter ID or correlation..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            aria-label="Status Filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
          >
            <option value="all">All Statuses</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
            <option value="waiting_approval">Waiting Approval</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Archived Runs ({filtered.length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 max-h-[560px] overflow-y-auto">
            {execsQuery.isLoading ? (
              <Skeleton className="h-40 w-full" />
            ) : !filtered.length ? (
              <EmptyState
                icon={<History className="h-5 w-5" />}
                title="No Historical Executions"
                description="Execute a workflow or adjust filters to inspect run history and checkpoints."
              />
            ) : (
              filtered.map((ex) => (
                <button
                  key={ex.id}
                  onClick={() => setSelectedId(ex.id)}
                  className={`w-full rounded-lg border p-3 text-left text-xs transition-colors ${
                    selected?.id === ex.id
                      ? "border-blue-500/50 bg-blue-600/10"
                      : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold">{ex.id.slice(0, 8)}</span>
                    <Badge
                      tone={
                        ex.status === "completed"
                          ? "success"
                          : ex.status === "waiting_approval"
                          ? "warning"
                          : "danger"
                      }
                    >
                      {ex.status}
                    </Badge>
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-[var(--muted-foreground)]">
                    {ex.correlation_id}
                  </p>
                  <p className="mt-0.5 text-[var(--muted-foreground)]">
                    {ex.steps.length} steps · {ex.total_tokens} tokens · $
                    {ex.estimated_cost_usd.toFixed(5)}
                  </p>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>Run Snapshot, Replay & Report Export</CardTitle>
                <CardDescription>
                  {selected
                    ? `Execution ${selected.id} · Correlation ${selected.correlation_id}`
                    : "Select an archived run to inspect."}
                </CardDescription>
              </div>
              {selected ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleDownloadReport(selected.id, "md")}
                  >
                    <Download className="h-3.5 w-3.5" />
                    Report (.md)
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleDownloadReport(selected.id, "json")}
                  >
                    <Download className="h-3.5 w-3.5" />
                    JSON
                  </Button>
                  <Button
                    size="sm"
                    onClick={() =>
                      replayMut.mutate({ id: selected.id, sideEffects: allowSideEffects })
                    }
                    disabled={replayMut.isPending}
                  >
                    <RotateCw className="h-3.5 w-3.5" />
                    {replayMut.isPending ? "Replaying..." : "Replay Execution"}
                  </Button>
                </div>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {!selected ? (
              <p className="text-[var(--muted-foreground)]">Select a run from the left panel.</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={allowSideEffects}
                      onChange={(e) => setAllowSideEffects(e.target.checked)}
                    />
                    <span>Allow non-idempotent external side effects during replay</span>
                  </label>
                  {!allowSideEffects ? (
                    <Badge tone="success">
                      <ShieldAlert className="h-3 w-3" /> Safe Replay (Side Effects Skipped)
                    </Badge>
                  ) : (
                    <Badge tone="warning">Live Side Effects Enabled</Badge>
                  )}
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <p className="mb-1 font-semibold">Recorded Input Payload</p>
                    <pre className="max-h-32 overflow-auto rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-[11px]">
                      {JSON.stringify(selected.input_payload_json, null, 2)}
                    </pre>
                  </div>
                  <div>
                    <p className="mb-1 font-semibold">Final Output Payload</p>
                    <pre className="max-h-32 overflow-auto rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-[11px]">
                      {JSON.stringify(selected.output_payload_json, null, 2)}
                    </pre>
                  </div>
                </div>

                <div>
                  <p className="mb-1.5 font-semibold">
                    Step Timeline ({selected.steps.length})
                  </p>
                  <div className="space-y-1.5 max-h-56 overflow-y-auto">
                    {selected.steps.map((st) => (
                      <div
                        key={st.id}
                        className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-medium">
                            {st.node_key}{" "}
                            <span className="text-[var(--muted-foreground)]">
                              ({st.node_type})
                            </span>
                          </span>
                          <Badge tone={st.status === "completed" ? "success" : "danger"}>
                            {st.status} · {st.duration_ms}ms · {st.total_tokens} tok
                          </Badge>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
