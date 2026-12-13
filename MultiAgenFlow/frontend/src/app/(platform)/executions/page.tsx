"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Check, Download, RefreshCw, RotateCcw, RotateCw, StopCircle, X } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  EmptyState,
  Skeleton,
} from "@/components/ui/primitives";
import { useProjectScope } from "@/hooks/use-project-scope";
import { ApiClientError, executionsApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

export default function ExecutionCenterPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeProjectId } = useProjectScope();
  const [selectedExecId, setSelectedExecId] = useState<string | null>(null);

  const execsQuery = useQuery({
    queryKey: ["executions", activeProjectId],
    queryFn: () => executionsApi.list({ project_id: activeProjectId || undefined }),
    enabled: Boolean(activeProjectId),
    refetchInterval: 4000,
  });

  const selected =
    (execsQuery.data || []).find((e) => e.id === selectedExecId) ||
    execsQuery.data?.[0] ||
    null;

  const approveMut = useMutation({
    mutationFn: ({ id, approved }: { id: string; approved: boolean }) =>
      executionsApi.approve(id, approved, approved ? "Approved in Execution Center" : "Rejected"),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      pushToast({ title: `Execution ${res.status}`, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Approval action failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const retryMut = useMutation({
    mutationFn: executionsApi.retry,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      pushToast({ title: "Execution retried", variant: "info" });
    },
  });

  const cancelMut = useMutation({
    mutationFn: executionsApi.cancel,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      pushToast({ title: "Execution cancelled", variant: "info" });
    },
  });

  const replayMut = useMutation({
    mutationFn: (id: string) => executionsApi.replay(id, { allow_side_effects: false }),
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["executions"] });
      setSelectedExecId(res.id);
      pushToast({ title: `Safe replay ${res.status}`, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Replay failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const handleExportReport = async (id: string) => {
    try {
      const rep = await executionsApi.report(id);
      const blob = new Blob([rep.markdown], { type: "text/markdown" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `execution-${id.slice(0, 8)}.md`;
      a.click();
      URL.revokeObjectURL(url);
      pushToast({ title: "Execution report downloaded", variant: "success" });
    } catch (err) {
      pushToast({
        title: "Report export failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold">Execution Center</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Monitor LangGraph workflow runs, inspect step traces, and resolve Human-in-the-Loop approvals.
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => execsQuery.refetch()}>
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </Button>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle>Workflow Executions ({execsQuery.data?.length || 0})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2 max-h-[540px] overflow-y-auto">
            {execsQuery.isLoading ? (
              <Skeleton className="h-36 w-full" />
            ) : !execsQuery.data?.length ? (
              <EmptyState
                icon={<Activity className="h-5 w-5" />}
                title="No Executions Yet"
                description="Run a workflow from the Workflow Builder to inspect live execution traces."
              />
            ) : (
              execsQuery.data.map((ex) => (
                <button
                  key={ex.id}
                  onClick={() => setSelectedExecId(ex.id)}
                  className={`w-full rounded-lg border p-3 text-left text-xs transition-colors ${
                    selected?.id === ex.id
                      ? "border-blue-500/50 bg-blue-600/10"
                      : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono">{ex.id.slice(0, 8)}</span>
                    <Badge
                      tone={
                        ex.status === "completed"
                          ? "success"
                          : ex.status === "waiting_approval"
                          ? "warning"
                          : ex.status === "running"
                          ? "info"
                          : "danger"
                      }
                    >
                      {ex.status}
                    </Badge>
                  </div>
                  <p className="mt-1 text-[var(--muted-foreground)]">
                    {ex.steps.length} steps · {ex.total_tokens} tokens · {ex.duration_ms}ms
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
                <CardTitle>Execution Trace & Controls</CardTitle>
                <CardDescription>
                  Correlation ID: {selected?.correlation_id || "—"}
                </CardDescription>
              </div>
              {selected ? (
                <div className="flex gap-1.5">
                  {selected.status === "waiting_approval" ? (
                    <>
                      <Button
                        size="sm"
                        onClick={() => approveMut.mutate({ id: selected.id, approved: true })}
                      >
                        <Check className="h-3.5 w-3.5" />
                        Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="danger"
                        onClick={() => approveMut.mutate({ id: selected.id, approved: false })}
                      >
                        <X className="h-3.5 w-3.5" />
                        Reject
                      </Button>
                    </>
                  ) : null}
                  {selected.status === "failed" || selected.status === "cancelled" ? (
                    <Button size="sm" variant="secondary" onClick={() => retryMut.mutate(selected.id)}>
                      <RotateCcw className="h-3.5 w-3.5" />
                      Retry
                    </Button>
                  ) : null}
                  {selected.status === "running" || selected.status === "queued" ? (
                    <Button size="sm" variant="danger" onClick={() => cancelMut.mutate(selected.id)}>
                      <StopCircle className="h-3.5 w-3.5" />
                      Cancel
                    </Button>
                  ) : null}
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => replayMut.mutate(selected.id)}
                    disabled={replayMut.isPending}
                  >
                    <RotateCw className="h-3.5 w-3.5" />
                    Safe Replay
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => handleExportReport(selected.id)}
                  >
                    <Download className="h-3.5 w-3.5" />
                    Report
                  </Button>
                </div>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {!selected ? (
              <p className="text-[var(--muted-foreground)]">Select an execution to inspect details.</p>
            ) : (
              <>
                {selected.error_message ? (
                  <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-red-400">
                    {selected.error_message}
                  </div>
                ) : null}

                <div>
                  <p className="mb-1.5 font-semibold">Node Steps ({selected.steps.length})</p>
                  <div className="space-y-1.5">
                    {selected.steps.map((st) => (
                      <div
                        key={st.id}
                        className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-medium">
                            {st.node_key} <span className="text-[var(--muted-foreground)]">({st.node_type})</span>
                          </span>
                          <Badge tone={st.status === "completed" ? "success" : "danger"}>
                            {st.status} · {st.duration_ms}ms
                          </Badge>
                        </div>
                        <pre className="mt-1.5 max-h-24 overflow-auto text-[11px] text-[var(--muted-foreground)]">
                          {JSON.stringify(st.output_payload_json, null, 2)}
                        </pre>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="mb-1.5 font-semibold">Output Payload</p>
                  <pre className="max-h-36 overflow-auto rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-[11px]">
                    {JSON.stringify(selected.output_payload_json, null, 2)}
                  </pre>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
