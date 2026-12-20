"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { workspacesApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

export function useProjectScope() {
  const activeWorkspaceId = useUIStore((s) => s.activeWorkspaceId);
  const activeProjectId = useUIStore((s) => s.activeProjectId);
  const setActiveScope = useUIStore((s) => s.setActiveScope);

  const workspacesQuery = useQuery({
    queryKey: ["workspaces"],
    queryFn: workspacesApi.listWorkspaces,
    staleTime: 60_000,
  });

  const projectsQuery = useQuery({
    queryKey: ["projects", activeWorkspaceId],
    queryFn: () => workspacesApi.listProjects(activeWorkspaceId || undefined),
    enabled: Boolean(activeWorkspaceId || workspacesQuery.data),
    staleTime: 60_000,
  });

  useEffect(() => {
    const workspaces = workspacesQuery.data || [];
    if (workspaces.length > 0 && (!activeWorkspaceId || !workspaces.some((w) => w.id === activeWorkspaceId))) {
      setActiveScope(workspaces[0].id, null);
    }
  }, [workspacesQuery.data, activeWorkspaceId, setActiveScope]);

  useEffect(() => {
    const projects = projectsQuery.data || [];
    if (projects.length > 0 && (!activeProjectId || !projects.some((p) => p.id === activeProjectId))) {
      setActiveScope(activeWorkspaceId || projects[0].workspace_id, projects[0].id);
    }
  }, [projectsQuery.data, activeWorkspaceId, activeProjectId, setActiveScope]);

  return {
    workspaces: workspacesQuery.data || [],
    projects: projectsQuery.data || [],
    activeWorkspaceId,
    activeProjectId,
    setActiveScope,
    isLoading: workspacesQuery.isLoading || projectsQuery.isLoading,
  };
}
