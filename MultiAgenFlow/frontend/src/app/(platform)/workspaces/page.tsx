"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FolderKanban, FolderPlus, Layers, Plus } from "lucide-react";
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
import { ApiClientError, workspacesApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

function toSlug(val: string) {
  return val.toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export default function WorkspacesPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { workspaces, projects, activeWorkspaceId, activeProjectId, setActiveScope, isLoading } =
    useProjectScope();

  const tenantQuery = useQuery({
    queryKey: ["tenant", "current"],
    queryFn: workspacesApi.currentTenant,
  });

  const [wsName, setWsName] = useState("");
  const [wsSlug, setWsSlug] = useState("");
  const [wsDesc, setWsDesc] = useState("");

  const [projName, setProjName] = useState("");
  const [projSlug, setProjSlug] = useState("");
  const [projDesc, setProjDesc] = useState("");

  const createWorkspaceMut = useMutation({
    mutationFn: workspacesApi.createWorkspace,
    onSuccess: (ws) => {
      queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setActiveScope(ws.id, null);
      setWsName("");
      setWsSlug("");
      setWsDesc("");
      pushToast({ title: "Workspace created", description: ws.name, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Workspace creation failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const createProjectMut = useMutation({
    mutationFn: workspacesApi.createProject,
    onSuccess: (proj) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setActiveScope(proj.workspace_id, proj.id);
      setProjName("");
      setProjSlug("");
      setProjDesc("");
      pushToast({ title: "Project created", description: proj.name, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Project creation failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Projects & Workspaces</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            Organize multi-tenant boundaries, resource quotas, and active project context.
          </p>
        </div>
        {tenantQuery.data ? (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge tone="info">Plan: {tenantQuery.data.plan_tier}</Badge>
            <Badge tone="neutral">
              Quota: {tenantQuery.data.quotas_json.max_storage_mb ?? 10240} MB Storage
            </Badge>
          </div>
        ) : null}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Workspaces Column */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-blue-400" />
              Workspaces ({workspaces.length})
            </CardTitle>
            <CardDescription>Select or create an isolated tenant workspace.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createWorkspaceMut.mutate({
                  name: wsName.trim(),
                  slug: toSlug(wsSlug || wsName),
                  description: wsDesc.trim(),
                });
              }}
              className="space-y-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3"
            >
              <p className="text-xs font-semibold">New Workspace</p>
              <div className="grid gap-2 sm:grid-cols-2">
                <Input
                  placeholder="Workspace Name"
                  required
                  value={wsName}
                  onChange={(e) => {
                    setWsName(e.target.value);
                    setWsSlug(toSlug(e.target.value));
                  }}
                />
                <Input
                  placeholder="workspace-slug"
                  required
                  value={wsSlug}
                  onChange={(e) => setWsSlug(toSlug(e.target.value))}
                />
              </div>
              <Input
                placeholder="Description (optional)"
                value={wsDesc}
                onChange={(e) => setWsDesc(e.target.value)}
              />
              <Button type="submit" size="sm" disabled={createWorkspaceMut.isPending}>
                <Plus className="h-3.5 w-3.5" />
                {createWorkspaceMut.isPending ? "Creating..." : "Create Workspace"}
              </Button>
            </form>

            {isLoading ? (
              <Skeleton className="h-28 w-full" />
            ) : workspaces.length === 0 ? (
              <EmptyState
                icon={<Layers className="h-5 w-5" />}
                title="No workspaces"
                description="Create your first workspace above."
              />
            ) : (
              <div className="space-y-2">
                {workspaces.map((ws) => {
                  const selected = ws.id === activeWorkspaceId;
                  return (
                    <button
                      key={ws.id}
                      onClick={() => setActiveScope(ws.id, null)}
                      className={`w-full rounded-lg border p-3 text-left transition-colors ${
                        selected
                          ? "border-blue-500/50 bg-blue-600/10"
                          : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-medium">{ws.name}</span>
                        <div className="flex items-center gap-1.5">
                          <Badge tone="neutral">{ws.project_count} projects</Badge>
                          {selected ? <Badge tone="info">Active</Badge> : null}
                        </div>
                      </div>
                      <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
                        {ws.slug} {ws.description ? `· ${ws.description}` : ""}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Projects Column */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FolderKanban className="h-4 w-4 text-sky-400" />
              Projects ({projects.length})
            </CardTitle>
            <CardDescription>
              Files, Knowledge Bases, Agents, and Workflows are scoped to the active project.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!activeWorkspaceId) return;
                createProjectMut.mutate({
                  workspace_id: activeWorkspaceId,
                  name: projName.trim(),
                  slug: toSlug(projSlug || projName),
                  description: projDesc.trim(),
                });
              }}
              className="space-y-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3"
            >
              <p className="text-xs font-semibold">New Project in Active Workspace</p>
              <div className="grid gap-2 sm:grid-cols-2">
                <Input
                  placeholder="Project Name"
                  required
                  value={projName}
                  onChange={(e) => {
                    setProjName(e.target.value);
                    setProjSlug(toSlug(e.target.value));
                  }}
                />
                <Input
                  placeholder="project-slug"
                  required
                  value={projSlug}
                  onChange={(e) => setProjSlug(toSlug(e.target.value))}
                />
              </div>
              <Input
                placeholder="Description (optional)"
                value={projDesc}
                onChange={(e) => setProjDesc(e.target.value)}
              />
              <Button
                type="submit"
                size="sm"
                disabled={!activeWorkspaceId || createProjectMut.isPending}
              >
                <FolderPlus className="h-3.5 w-3.5" />
                {createProjectMut.isPending ? "Creating..." : "Create Project"}
              </Button>
            </form>

            {isLoading ? (
              <Skeleton className="h-28 w-full" />
            ) : projects.length === 0 ? (
              <EmptyState
                icon={<FolderKanban className="h-5 w-5" />}
                title="No projects in this workspace"
                description="Create a project to start uploading files and building knowledge bases."
              />
            ) : (
              <div className="space-y-2">
                {projects.map((proj) => {
                  const selected = proj.id === activeProjectId;
                  return (
                    <button
                      key={proj.id}
                      onClick={() => setActiveScope(proj.workspace_id, proj.id)}
                      className={`w-full rounded-lg border p-3 text-left transition-colors ${
                        selected
                          ? "border-emerald-500/50 bg-emerald-500/10"
                          : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-medium">{proj.name}</span>
                        {selected ? (
                          <Badge tone="success">
                            <Check className="h-3 w-3" /> Selected
                          </Badge>
                        ) : (
                          <Badge tone="neutral">{proj.status}</Badge>
                        )}
                      </div>
                      <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">
                        {proj.slug} {proj.description ? `· ${proj.description}` : ""}
                      </p>
                    </button>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
