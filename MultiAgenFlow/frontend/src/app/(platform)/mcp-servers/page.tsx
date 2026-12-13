"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Boxes,
  CheckCircle2,
  PlugZap,
  Plus,
  ShieldCheck,
  Terminal,
  Trash2,
  Wrench,
  XCircle,
} from "lucide-react";
import Link from "next/link";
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
import type { MCPServerTestResult } from "@/types/platform";

export default function MCPServersPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();

  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [description, setDescription] = useState("");
  const [transport, setTransport] = useState<"streamable_http" | "sse" | "stdio">("streamable_http");
  const [serverUrl, setServerUrl] = useState("");
  const [stdioCommand, setStdioCommand] = useState("python");
  const [stdioArgsText, setStdioArgsText] = useState("");
  const [authType, setAuthType] = useState<"none" | "bearer" | "api_key" | "custom_headers">("none");
  const [credentialsSecret, setCredentialsSecret] = useState("");
  const [allowlisted, setAllowlisted] = useState(true);
  const [requiresApproval, setRequiresApproval] = useState(false);
  const [timeoutSeconds, setTimeoutSeconds] = useState(30);
  const [maxRetries, setMaxRetries] = useState(1);
  const [testResults, setTestResults] = useState<Record<string, MCPServerTestResult>>({});

  const serversQuery = useQuery({
    queryKey: ["mcp-servers", activeProjectId],
    queryFn: () => mcpApi.listServers(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });

  const createMut = useMutation({
    mutationFn: mcpApi.createServer,
    onSuccess: (srv) => {
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      setName("");
      setSlug("");
      setDescription("");
      setServerUrl("");
      setStdioArgsText("");
      setCredentialsSecret("");
      pushToast({ title: `Registered MCP Server: ${srv.name}`, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to register MCP Server",
        description: err instanceof ApiClientError ? err.message : "Validation error",
        variant: "error",
      });
    },
  });

  const discoverMut = useMutation({
    mutationFn: mcpApi.discoverTools,
    onSuccess: (res) => {
      setTestResults((prev) => ({ ...prev, [res.server_id]: res }));
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      pushToast({
        title: res.healthy
          ? `Discovered ${res.discovered_tools_count} tools`
          : "MCP server check failed",
        description: res.detail,
        variant: res.healthy ? "success" : "error",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Discovery failed",
        description: err instanceof ApiClientError ? err.message : "Connection error",
        variant: "error",
      });
    },
  });

  const updateMut = useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Parameters<typeof mcpApi.updateServer>[1];
    }) => mcpApi.updateServer(id, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      pushToast({ title: "Server policy updated", variant: "success" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: mcpApi.deleteServer,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mcp-servers"] });
      queryClient.invalidateQueries({ queryKey: ["mcp-tools"] });
      pushToast({ title: "MCP server deleted", variant: "info" });
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeWorkspaceId || !activeProjectId) {
      pushToast({ title: "Select an active workspace and project first", variant: "error" });
      return;
    }
    const cleanSlug =
      slug.trim() ||
      name
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
    const argsList = stdioArgsText
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);

    createMut.mutate({
      workspace_id: activeWorkspaceId,
      project_id: activeProjectId,
      name: name.trim(),
      slug: cleanSlug,
      description: description.trim(),
      transport,
      server_url: transport === "stdio" ? null : serverUrl.trim(),
      stdio_command: transport === "stdio" ? stdioCommand.trim() : null,
      stdio_args_json: transport === "stdio" ? argsList : [],
      auth_type: authType,
      credentials_secret: credentialsSecret,
      allowlisted,
      timeout_seconds: timeoutSeconds,
      max_retries: maxRetries,
      requires_approval: requiresApproval,
    });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">MCP Server Registry & Gateway</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Register Model Context Protocol servers, enforce SSRF & executable allowlists, encrypt credentials, and discover tools.
          </p>
        </div>
        <Link href="/tools">
          <Button size="sm" variant="secondary">
            <Wrench className="h-3.5 w-3.5" />
            Open Tool Registry
          </Button>
        </Link>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Boxes className="h-4 w-4 text-blue-400" />
              Register MCP Server
            </CardTitle>
            <CardDescription>
              Credentials are encrypted server-side and never exposed to agents or browsers.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmit} className="space-y-3 text-xs">
              <Input
                placeholder="Server Name (e.g. GitHub Enterprise MCP)"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
              <Input
                placeholder="Slug (optional, e.g. github-mcp)"
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
              />
              <Input
                placeholder="Description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />

              <div className="space-y-1">
                <label className="text-[11px] font-medium text-[var(--muted-foreground)]">
                  Transport Protocol
                </label>
                <select
                  aria-label="MCP Transport"
                  value={transport}
                  onChange={(e) =>
                    setTransport(e.target.value as "streamable_http" | "sse" | "stdio")
                  }
                  className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                >
                  <option value="streamable_http">Streamable HTTP (Recommended)</option>
                  <option value="sse">SSE (HTTP Server-Sent Events)</option>
                  <option value="stdio">Controlled Local stdio</option>
                </select>
              </div>

              {transport === "stdio" ? (
                <div className="space-y-2 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5">
                  <div className="flex items-center gap-1.5 text-[11px] font-medium text-blue-400">
                    <Terminal className="h-3.5 w-3.5" />
                    Allowlisted executables: python, python3, node, npx, uvx
                  </div>
                  <Input
                    placeholder="Executable (e.g. python)"
                    value={stdioCommand}
                    onChange={(e) => setStdioCommand(e.target.value)}
                    required
                  />
                  <Input
                    placeholder="Comma-separated args (e.g. -m, my_mcp_server)"
                    value={stdioArgsText}
                    onChange={(e) => setStdioArgsText(e.target.value)}
                  />
                </div>
              ) : (
                <Input
                  placeholder="Server URL (https://mcp.example.com/mcp)"
                  value={serverUrl}
                  onChange={(e) => setServerUrl(e.target.value)}
                  required
                />
              )}

              <div className="space-y-1">
                <label className="text-[11px] font-medium text-[var(--muted-foreground)]">
                  Authentication Mode
                </label>
                <select
                  aria-label="Authentication Mode"
                  value={authType}
                  onChange={(e) =>
                    setAuthType(
                      e.target.value as "none" | "bearer" | "api_key" | "custom_headers"
                    )
                  }
                  className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--surface-muted)] px-3 text-xs"
                >
                  <option value="none">None</option>
                  <option value="bearer">Bearer Token</option>
                  <option value="api_key">X-API-Key Header</option>
                  <option value="custom_headers">Custom Headers JSON</option>
                </select>
              </div>

              {authType !== "none" ? (
                <Input
                  type="password"
                  placeholder={
                    authType === "custom_headers"
                      ? '{"Authorization": "Token ..."}'
                      : "Credential / Token Secret"
                  }
                  value={credentialsSecret}
                  onChange={(e) => setCredentialsSecret(e.target.value)}
                />
              ) : null}

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Timeout (s)</label>
                  <Input
                    type="number"
                    min={1}
                    max={300}
                    value={timeoutSeconds}
                    onChange={(e) => setTimeoutSeconds(Number(e.target.value) || 30)}
                  />
                </div>
                <div>
                  <label className="text-[11px] text-[var(--muted-foreground)]">Max Retries</label>
                  <Input
                    type="number"
                    min={0}
                    max={5}
                    value={maxRetries}
                    onChange={(e) => setMaxRetries(Number(e.target.value) || 0)}
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 pt-1">
                <input
                  type="checkbox"
                  checked={allowlisted}
                  onChange={(e) => setAllowlisted(e.target.checked)}
                />
                <span>Allowlist server in MCP Gateway</span>
              </label>

              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={requiresApproval}
                  onChange={(e) => setRequiresApproval(e.target.checked)}
                />
                <span>Require human approval for all tools</span>
              </label>

              <Button type="submit" className="w-full" disabled={createMut.isPending}>
                <Plus className="h-4 w-4" />
                {createMut.isPending ? "Registering..." : "Register MCP Server"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>
              Configured MCP Servers ({serversQuery.data?.length || 0})
            </CardTitle>
            <CardDescription>
              Run connectivity & tool discovery checks through the centralized MCP Gateway.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {serversQuery.isLoading ? (
              <Skeleton className="h-40 w-full" />
            ) : !serversQuery.data?.length ? (
              <EmptyState
                icon={<Boxes className="h-5 w-5" />}
                title="No MCP Servers Registered"
                description="Register a streamable_http, sse, or stdio MCP server on the left to discover tools."
              />
            ) : (
              serversQuery.data.map((srv) => {
                const lastRes = testResults[srv.id];
                return (
                  <div
                    key={srv.id}
                    className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-4 space-y-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold">{srv.name}</span>
                          <Badge tone="info">{srv.transport}</Badge>
                          <Badge
                            tone={
                              srv.health_status === "healthy"
                                ? "success"
                                : srv.health_status === "unhealthy"
                                ? "danger"
                                : "neutral"
                            }
                          >
                            {srv.health_status}
                          </Badge>
                          {srv.allowlisted ? (
                            <Badge tone="success">
                              <ShieldCheck className="h-3 w-3" /> allowlisted
                            </Badge>
                          ) : (
                            <Badge tone="warning">blocked</Badge>
                          )}
                          {srv.requires_approval ? (
                            <Badge tone="warning">approval required</Badge>
                          ) : null}
                          {srv.has_credentials ? (
                            <Badge tone="neutral">secret: {srv.credential_hint}</Badge>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {srv.transport === "stdio"
                            ? `${srv.stdio_command || ""} ${(srv.stdio_args_json || []).join(" ")}`
                            : srv.server_url}{" "}
                          · timeout {srv.timeout_seconds}s · {srv.max_retries} retries ·{" "}
                          {srv.tools.length} tools
                        </p>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => discoverMut.mutate(srv.id)}
                          disabled={discoverMut.isPending}
                        >
                          <PlugZap className="h-3.5 w-3.5" />
                          Discover Tools
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            updateMut.mutate({
                              id: srv.id,
                              payload: { allowlisted: !srv.allowlisted },
                            })
                          }
                        >
                          {srv.allowlisted ? "Revoke Allowlist" : "Allowlist"}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() =>
                            updateMut.mutate({
                              id: srv.id,
                              payload: { is_enabled: !srv.is_enabled },
                            })
                          }
                        >
                          {srv.is_enabled ? "Disable" : "Enable"}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-red-400 hover:text-red-300"
                          onClick={() => deleteMut.mutate(srv.id)}
                          aria-label={`Delete ${srv.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>

                    {lastRes ? (
                      <div
                        className={`flex items-center gap-2 rounded-lg border px-3 py-2 text-xs ${
                          lastRes.healthy
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-red-500/30 bg-red-500/10 text-red-300"
                        }`}
                      >
                        {lastRes.healthy ? (
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5" />
                        )}
                        <span>
                          {lastRes.detail} ({lastRes.discovered_tools_count} discovered tools)
                        </span>
                      </div>
                    ) : null}

                    {srv.tools.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {srv.tools.map((tool) => (
                          <Badge
                            key={tool.id}
                            tone={tool.is_enabled ? "neutral" : "warning"}
                          >
                            {tool.name}
                            {tool.requires_approval ? " (approval)" : ""}
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
