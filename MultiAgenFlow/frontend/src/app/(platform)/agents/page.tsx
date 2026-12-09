"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, CheckCircle2, Copy, Network, PauseCircle, Plus, Trash2 } from "lucide-react";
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
import { agentsApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

const AGENT_TYPES = [
  "all",
  "supervisor",
  "research",
  "document_analysis",
  "data_extraction",
  "coding",
  "sql",
  "rag",
  "validation",
  "summarization",
  "custom",
];

export default function AgentRegistryPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeProjectId } = useProjectScope();

  const [typeFilter, setTypeFilter] = useState("all");
  const [search, setSearch] = useState("");

  const agentsQuery = useQuery({
    queryKey: ["agents", activeProjectId, typeFilter],
    queryFn: () =>
      agentsApi.list({
        project_id: activeProjectId || undefined,
        agent_type: typeFilter === "all" ? undefined : typeFilter,
      }),
    enabled: Boolean(activeProjectId),
  });

  const publishMut = useMutation({
    mutationFn: agentsApi.publish,
    onSuccess: (a) => {
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      pushToast({ title: "Agent published", description: `${a.name} v${a.published_version}`, variant: "success" });
    },
  });

  const disableMut = useMutation({
    mutationFn: agentsApi.disable,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      pushToast({ title: "Agent disabled", variant: "info" });
    },
  });

  const cloneMut = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      agentsApi.clone(id, {
        name: `${name} Copy`,
        slug: `${name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-copy-${Date.now().toString().slice(-4)}`,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      pushToast({ title: "Agent cloned", variant: "success" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: agentsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["agents"] });
      pushToast({ title: "Agent deleted", variant: "info" });
    },
  });

  const filtered = (agentsQuery.data || []).filter((a) =>
    search.trim()
      ? a.name.toLowerCase().includes(search.toLowerCase()) ||
        a.description.toLowerCase().includes(search.toLowerCase())
      : true
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Agent Registry</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Manage versioned enterprise agents, publish immutable releases, clone templates, or open in the Visual Studio.
          </p>
        </div>
        <Link href="/agent-builder">
          <Button size="sm">
            <Plus className="h-3.5 w-3.5" />
            New Agent in Studio
          </Button>
        </Link>
      </div>

      <div className="flex flex-wrap gap-3">
        <Input
          className="w-64"
          placeholder="Search agents..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="h-9 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-3 text-xs"
        >
          {AGENT_TYPES.map((t) => (
            <option key={t} value={t}>
              Type: {t}
            </option>
          ))}
        </select>
      </div>

      {agentsQuery.isLoading ? (
        <Skeleton className="h-44 w-full" />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={<Bot className="h-5 w-5" />}
          title="No Agents Found"
          description="Create and configure your first multi-agent worker or supervisor in the Visual Agent Builder."
          action={
            <Link href="/agent-builder">
              <Button size="sm">Open Agent Builder</Button>
            </Link>
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((ag) => (
            <Card key={ag.id} className="flex flex-col justify-between">
              <CardHeader>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">{ag.name}</CardTitle>
                    <CardDescription>{ag.description || ag.slug}</CardDescription>
                  </div>
                  <Badge
                    tone={
                      ag.status === "published"
                        ? "success"
                        : ag.status === "disabled"
                        ? "danger"
                        : "warning"
                    }
                  >
                    {ag.status}
                  </Badge>
                </div>
              </CardHeader>
              <CardContent className="space-y-4 text-xs">
                <div className="flex flex-wrap gap-1.5">
                  <Badge tone="info">{ag.agent_type}</Badge>
                  <Badge tone="neutral">v{ag.current_version}</Badge>
                  <Badge tone="neutral">
                    {ag.active_config?.knowledge_base_ids_json.length || 0} KBs
                  </Badge>
                  <Badge tone="neutral">
                    {ag.active_config?.tool_permissions_json.length || 0} tools
                  </Badge>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[var(--border)]">
                  <Link href={`/agent-builder?agentId=${ag.id}`}>
                    <Button size="sm" variant="secondary">
                      <Network className="h-3.5 w-3.5" />
                      Edit
                    </Button>
                  </Link>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => publishMut.mutate(ag.id)}
                    title="Publish current version"
                  >
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                    Publish
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => cloneMut.mutate({ id: ag.id, name: ag.name })}
                    title="Clone"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => disableMut.mutate(ag.id)}
                    title="Disable"
                  >
                    <PauseCircle className="h-3.5 w-3.5 text-amber-400" />
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="text-red-400"
                    onClick={() => deleteMut.mutate(ag.id)}
                    title="Delete"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
