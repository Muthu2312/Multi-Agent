"use client";

import React, { useMemo, useState } from "react";
import dynamic from "next/dynamic";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Play,
  Search,
  ShieldAlert,
  Wrench,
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
  EmptyState,
  Input,
  Skeleton,
} from "@/components/ui/primitives";
import { useProjectScope } from "@/hooks/use-project-scope";
import { ApiClientError, mcpApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type { BuiltinToolItem, MCPToolItem, ToolExecutionItem } from "@/types/platform";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), { ssr: false });

type SelectedTool =
  | { kind: "builtin"; tool: BuiltinToolItem }
  | { kind: "mcp"; tool: MCPToolItem };

export default function ToolRegistryPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();

  const [search, setSearch] = useState("");
  const [sourceFilter, setSourceFilter] = useState<"all" | "builtin" | "mcp">("all");
  const [selected, setSelected] = useState<SelectedTool | null>(null);
  const [argsJson, setArgsJson] = useState('{\n  "expression": "6 * 7"\n}');
  const [approvalGranted, setApprovalGranted] = useState(false);
  const [lastExecResult, setLastExecResult] = useState<ToolExecutionItem | null>(null);

  const builtinQuery = useQuery({
    queryKey: ["builtin-tools"],
    queryFn: mcpApi.listBuiltinTools,
  });

  const mcpToolsQuery = useQuery({
    queryKey: ["mcp-tools"],
    queryFn: () => mcpApi.listTools(),
  });

  const serversQuery = useQuery({
    queryKey: ["mcp-servers", activeProjectId],
    queryFn: () => mcpApi.listServers(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });

  const toolExecsQuery = useQuery({
    queryKey: ["tool-executions", activeProjectId],
    queryFn: () => mcpApi.listToolExecutions(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });

  const serverNamesById = useMemo(() => {
    const map: Record<string, string> = {};
    for (const s of serversQuery.data || []) {
      map[s.id] = s.name;
    }
    return map;
  }, [serversQuery.data]);

  const combinedTools = useMemo(() => {
    const items: SelectedTool[] = [];
    if (sourceFilter !== "mcp") {
      for (const b of builtinQuery.data || []) {
        items.push({ kind: "builtin", tool: b });
      }
    }
    if (sourceFilter !== "builtin") {
      for (const m of mcpToolsQuery.data || []) {
        items.push({ kind: "mcp", tool: m });
      }
    }
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.tool.name.toLowerCase().includes(q) ||
        item.tool.description.toLowerCase().includes(q)
    );
  }, [builtinQuery.data, mcpToolsQuery.data, search, sourceFilter]);

  const activeSelection = selected || combinedTools[0] || null;

  const updateToolMut = useMutation({
    mutationFn: ({
      toolId,
      payload,
    }: {
      toolId: string;
      payload: { is_enabled?: boolean; requires_approval?: boolean };
    }) => mcpApi.updateTool(toolId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      pushToast({ title: "Tool policy updated", variant: "success" });
    },
  });

  const testToolMut = useMutation({
    mutationFn: async () => {
      if (!activeSelection) throw new Error("No tool selected");
      let parsedArgs: Record<string, unknown> = {};
      try {
        parsedArgs = JSON.parse(argsJson || "{}") as Record<string, unknown>;
      } catch {
        throw new Error("Arguments must be valid JSON");
      }
      if (activeSelection.kind === "mcp") {
        return mcpApi.testMcpTool(activeSelection.tool.id, {
          arguments: parsedArgs,
          approval_granted: approvalGranted,
        });
      }
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Select a workspace and project first");
      }
      return mcpApi.testBuiltinTool(
        activeSelection.tool.name,
        activeWorkspaceId,
        activeProjectId,
        { arguments: parsedArgs, approval_granted: approvalGranted }
      );
    },
    onSuccess: (res) => {
      setLastExecResult(res);
      queryClient.invalidateQueries({ queryKey: ["tool-executions"] });
      pushToast({
        title: `Tool ${res.tool_name}: ${res.status}`,
        description: res.error_message || `${res.duration_ms}ms`,
        variant: res.status === "completed" ? "success" : "error",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Tool invocation blocked or failed",
        description:
          err instanceof ApiClientError
            ? err.message
            : err instanceof Error
            ? err.message
            : "Execution error",
        variant: "error",
      });
    },
  });

  const handleSelectTool = (item: SelectedTool) => {
    setSelected(item);
    setLastExecResult(null);
    if (item.kind === "builtin") {
      if (item.tool.name === "calculate") {
        setArgsJson('{\n  "expression": "6 * 7 + 8"\n}');
      } else if (item.tool.name === "extract_entities") {
        setArgsJson('{\n  "text": "Contact ops@acme.dev about https://acme.dev release 2026-12-01"\n}');
      } else {
        setArgsJson('{\n  "data": {"service": {"status": "healthy"}},\n  "path": "service.status"\n}');
      }
    } else {
      const props = (item.tool.input_schema_json?.properties || {}) as Record<string, unknown>;
      const template: Record<string, string> = {};
      for (const k of Object.keys(props)) {
        template[k] = "";
      }
      setArgsJson(JSON.stringify(template, null, 2));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Tool Registry & Policy Inspector</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Inspect discoverable MCP and built-in tool JSON schemas, enforce approval policies, and test tools through the audited MCP Gateway.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted-foreground)]" />
            <Input
              className="w-56 pl-8"
              placeholder="Search tools..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <select
            aria-label="Filter Tool Source"
            value={sourceFilter}
            onChange={(e) => setSourceFilter(e.target.value as "all" | "builtin" | "mcp")}
            className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
          >
            <option value="all">All Sources</option>
            <option value="builtin">Built-in Only</option>
            <option value="mcp">MCP Tools Only</option>
          </select>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Registered Tools ({combinedTools.length})</CardTitle>
            <CardDescription>Click a tool to inspect schema & execute via Gateway.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 max-h-[520px] overflow-y-auto">
            {builtinQuery.isLoading || mcpToolsQuery.isLoading ? (
              <Skeleton className="h-44 w-full" />
            ) : !combinedTools.length ? (
              <EmptyState
                icon={<Wrench className="h-5 w-5" />}
                title="No Tools Match Filter"
                description="Register and discover an MCP server or clear the search filter."
              />
            ) : (
              combinedTools.map((item) => {
                const key =
                  item.kind === "builtin" ? `builtin:${item.tool.name}` : `mcp:${item.tool.id}`;
                const isSelected =
                  activeSelection &&
                  ((activeSelection.kind === "builtin" &&
                    item.kind === "builtin" &&
                    activeSelection.tool.name === item.tool.name) ||
                    (activeSelection.kind === "mcp" &&
                      item.kind === "mcp" &&
                      activeSelection.tool.id === item.tool.id));
                return (
                  <button
                    key={key}
                    onClick={() => handleSelectTool(item)}
                    className={`w-full rounded-lg border p-3 text-left text-xs transition-colors ${
                      isSelected
                        ? "border-blue-500/50 bg-blue-600/10"
                        : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold">{item.tool.name}</span>
                      <div className="flex items-center gap-1">
                        <Badge tone={item.kind === "builtin" ? "info" : "neutral"}>
                          {item.kind === "builtin"
                            ? "builtin"
                            : serverNamesById[item.tool.mcp_server_id] || "mcp"}
                        </Badge>
                        {item.kind === "mcp" && !item.tool.is_enabled ? (
                          <Badge tone="danger">disabled</Badge>
                        ) : null}
                        {item.kind === "mcp" && item.tool.requires_approval ? (
                          <Badge tone="warning">approval</Badge>
                        ) : null}
                      </div>
                    </div>
                    <p className="mt-1 text-[var(--muted-foreground)] line-clamp-2">
                      {item.tool.description || "No description provided."}
                    </p>
                  </button>
                );
              })
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-3">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle>
                  {activeSelection ? activeSelection.tool.name : "Schema Inspector & Test Runner"}
                </CardTitle>
                <CardDescription>
                  {activeSelection?.tool.description || "Select a tool from the registry."}
                </CardDescription>
              </div>
              {activeSelection?.kind === "mcp" ? (
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      updateToolMut.mutate({
                        toolId: activeSelection.tool.id,
                        payload: { is_enabled: !activeSelection.tool.is_enabled },
                      })
                    }
                  >
                    {activeSelection.tool.is_enabled ? "Disable Tool" : "Enable Tool"}
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() =>
                      updateToolMut.mutate({
                        toolId: activeSelection.tool.id,
                        payload: {
                          requires_approval: !activeSelection.tool.requires_approval,
                        },
                      })
                    }
                  >
                    <ShieldAlert className="h-3.5 w-3.5" />
                    {activeSelection.tool.requires_approval
                      ? "Remove Approval Gate"
                      : "Require Approval"}
                  </Button>
                </div>
              ) : null}
            </div>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {!activeSelection ? (
              <p className="text-[var(--muted-foreground)]">Select a tool to inspect.</p>
            ) : (
              <>
                <div>
                  <p className="mb-1.5 font-semibold">Input JSON Schema</p>
                  <div className="h-44 overflow-hidden rounded-lg border border-[var(--border)]">
                    <MonacoEditor
                      height="176px"
                      defaultLanguage="json"
                      theme="vs-dark"
                      value={JSON.stringify(activeSelection.tool.input_schema_json, null, 2)}
                      options={{
                        readOnly: true,
                        minimap: { enabled: false },
                        fontSize: 12,
                        scrollBeyondLastLine: false,
                      }}
                    />
                  </div>
                </div>

                <div>
                  <p className="mb-1.5 font-semibold">Test Arguments (JSON)</p>
                  <textarea
                    aria-label="Tool Test Arguments"
                    className="h-28 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 font-mono text-xs"
                    value={argsJson}
                    onChange={(e) => setArgsJson(e.target.value)}
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={approvalGranted}
                      onChange={(e) => setApprovalGranted(e.target.checked)}
                    />
                    <span>Simulate Human Approval Granted (for policy-gated tools)</span>
                  </label>

                  <Button
                    size="sm"
                    onClick={() => testToolMut.mutate()}
                    disabled={testToolMut.isPending}
                  >
                    <Play className="h-3.5 w-3.5" />
                    {testToolMut.isPending ? "Executing..." : "Invoke via MCP Gateway"}
                  </Button>
                </div>

                {lastExecResult ? (
                  <div className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="flex items-center gap-1.5 font-semibold">
                        {lastExecResult.status === "completed" ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                        ) : (
                          <XCircle className="h-4 w-4 text-red-400" />
                        )}
                        Gateway Result ({lastExecResult.status})
                      </span>
                      <span className="font-mono text-[11px] text-[var(--muted-foreground)]">
                        {lastExecResult.correlation_id} · {lastExecResult.duration_ms}ms
                      </span>
                    </div>
                    {lastExecResult.error_message ? (
                      <p className="text-red-400">{lastExecResult.error_message}</p>
                    ) : null}
                    <pre className="max-h-36 overflow-auto text-[11px]">
                      {JSON.stringify(lastExecResult.output_payload_json, null, 2)}
                    </pre>
                  </div>
                ) : null}
              </>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Tool Execution Audit Log ({toolExecsQuery.data?.length || 0})</CardTitle>
          <CardDescription>
            Every built-in and MCP tool invocation audited with status, correlation ID, and latency.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {!toolExecsQuery.data?.length ? (
            <p className="text-xs text-[var(--muted-foreground)]">No tool executions recorded yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border)] text-[var(--muted-foreground)]">
                    <th className="py-2 pr-3">Tool</th>
                    <th className="py-2 pr-3">Source</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Duration</th>
                    <th className="py-2 pr-3">Correlation ID</th>
                    <th className="py-2">Error / Output Preview</th>
                  </tr>
                </thead>
                <tbody>
                  {toolExecsQuery.data.map((row) => (
                    <tr key={row.id} className="border-b border-[var(--border)]/60">
                      <td className="py-2 pr-3 font-mono font-medium">{row.tool_name}</td>
                      <td className="py-2 pr-3">
                        <Badge tone="info">{row.source_type}</Badge>
                      </td>
                      <td className="py-2 pr-3">
                        <Badge
                          tone={
                            row.status === "completed"
                              ? "success"
                              : row.status === "blocked"
                              ? "warning"
                              : "danger"
                          }
                        >
                          {row.status}
                        </Badge>
                      </td>
                      <td className="py-2 pr-3">{row.duration_ms}ms</td>
                      <td className="py-2 pr-3 font-mono text-[var(--muted-foreground)]">
                        {row.correlation_id}
                      </td>
                      <td className="py-2 font-mono text-[11px] text-[var(--muted-foreground)] max-w-xs truncate">
                        {row.error_message || JSON.stringify(row.output_payload_json)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
