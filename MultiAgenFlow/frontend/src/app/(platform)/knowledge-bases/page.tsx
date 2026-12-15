"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Database, FileCheck2, Plus, Search, Trash2, Unlink } from "lucide-react";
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
import { ApiClientError, documentsApi, knowledgeBasesApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type { KnowledgeQueryResponse } from "@/types/platform";

export default function KnowledgeBasesPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId } = useProjectScope();

  const [kbName, setKbName] = useState("");
  const [kbDesc, setKbDesc] = useState("");
  const [topK, setTopK] = useState(5);
  const [rerank, setRerank] = useState(true);
  const [selectedKbId, setSelectedKbId] = useState<string | null>(null);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [queryText, setQueryText] = useState("");
  const [queryResult, setQueryResult] = useState<KnowledgeQueryResponse | null>(null);

  const kbsQuery = useQuery({
    queryKey: ["knowledge-bases", activeProjectId],
    queryFn: () => knowledgeBasesApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });

  const docsQuery = useQuery({
    queryKey: ["documents", activeProjectId],
    queryFn: () => documentsApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
  });

  const createKbMut = useMutation({
    mutationFn: knowledgeBasesApi.create,
    onSuccess: (kb) => {
      queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
      setSelectedKbId(kb.id);
      setKbName("");
      setKbDesc("");
      pushToast({ title: "Knowledge base created", description: kb.name, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to create KB",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const attachMut = useMutation({
    mutationFn: () => knowledgeBasesApi.attachDocuments(selectedKbId!, selectedDocIds),
    onSuccess: (kb) => {
      queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
      setSelectedDocIds([]);
      pushToast({
        title: "Documents attached",
        description: `${kb.document_count} document(s) indexed in ${kb.name}`,
        variant: "success",
      });
    },
  });

  const detachMut = useMutation({
    mutationFn: (documentId: string) =>
      knowledgeBasesApi.detachDocument(selectedKbId!, documentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
      pushToast({
        title: "Document detached",
        description: "Removed from this knowledge base.",
        variant: "info",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Detach failed",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const selectedKb = useMemo(
    () => kbsQuery.data?.find((kb) => kb.id === selectedKbId) || null,
    [kbsQuery.data, selectedKbId]
  );

  const attachedDocIdSet = useMemo(
    () => new Set(selectedKb?.document_ids || []),
    [selectedKb]
  );

  const attachedDocs = useMemo(
    () => (docsQuery.data || []).filter((doc) => attachedDocIdSet.has(doc.id)),
    [docsQuery.data, attachedDocIdSet]
  );

  const availableDocs = useMemo(
    () => (docsQuery.data || []).filter((doc) => !attachedDocIdSet.has(doc.id)),
    [docsQuery.data, attachedDocIdSet]
  );

  const queryMut = useMutation({
    mutationFn: () =>
      knowledgeBasesApi.query(selectedKbId!, { query: queryText, top_k: topK, rerank }),
    onSuccess: (data) => setQueryResult(data),
    onError: (err) => {
      pushToast({
        title: "Retrieval error",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const deleteKbMut = useMutation({
    mutationFn: (id: string) => knowledgeBasesApi.delete(id),
    onSuccess: () => {
      setSelectedKbId(null);
      setQueryResult(null);
      queryClient.invalidateQueries({ queryKey: ["knowledge-bases"] });
    },
  });

  if (!activeProjectId) {
    return (
      <EmptyState
        icon={<Database className="h-5 w-5" />}
        title="No Active Project"
        description="Select or create a project in Projects / Workspaces first."
        action={
          <Link href="/workspaces">
            <Button size="sm">Open Workspaces</Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold">Knowledge Bases & Hybrid RAG</h2>
        <p className="text-xs text-[var(--muted-foreground)]">
          Create pgvector knowledge bases, attach processed documents, and test retrieval with citations.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Create & List KBs */}
        <Card>
          <CardHeader>
            <CardTitle>Knowledge Bases ({kbsQuery.data?.length || 0})</CardTitle>
            <CardDescription>Project-isolated RAG collections.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!activeWorkspaceId || !activeProjectId) return;
                createKbMut.mutate({
                  workspace_id: activeWorkspaceId,
                  project_id: activeProjectId,
                  name: kbName.trim(),
                  description: kbDesc.trim(),
                  top_k: topK,
                  similarity_threshold: 0.05,
                  rerank_enabled: rerank,
                });
              }}
              className="space-y-2.5 rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3"
            >
              <Input
                placeholder="Knowledge Base Name"
                required
                value={kbName}
                onChange={(e) => setKbName(e.target.value)}
              />
              <Input
                placeholder="Description"
                value={kbDesc}
                onChange={(e) => setKbDesc(e.target.value)}
              />
              <div className="flex items-center justify-between gap-2 text-xs">
                <label className="flex items-center gap-1.5">
                  <span>Top-K</span>
                  <Input
                    type="number"
                    min={1}
                    max={25}
                    className="w-16 h-7"
                    value={topK}
                    onChange={(e) => setTopK(Number(e.target.value))}
                  />
                </label>
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={rerank}
                    onChange={(e) => setRerank(e.target.checked)}
                  />
                  <span>Rerank</span>
                </label>
              </div>
              <Button type="submit" size="sm" className="w-full" disabled={createKbMut.isPending}>
                <Plus className="h-3.5 w-3.5" />
                Create Knowledge Base
              </Button>
            </form>

            {kbsQuery.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              <div className="space-y-2">
                {kbsQuery.data?.map((kb) => (
                  <div
                    key={kb.id}
                    onClick={() => {
                      setSelectedKbId(kb.id);
                      setSelectedDocIds([]);
                    }}
                    className={`flex cursor-pointer items-center justify-between rounded-lg border p-3 ${
                      selectedKbId === kb.id
                        ? "border-blue-500/50 bg-blue-600/10"
                        : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                    }`}
                  >
                    <div>
                      <p className="text-sm font-medium">{kb.name}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {kb.document_count} docs · top_k={kb.top_k}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-red-400"
                      onClick={(e) => {
                        e.stopPropagation();
                        deleteKbMut.mutate(kb.id);
                      }}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Attach Documents & Retrieval Tester */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <FileCheck2 className="h-4 w-4 text-emerald-400" />
              Attach Documents & Test Hybrid Retrieval
            </CardTitle>
            <CardDescription>
              Select a Knowledge Base on the left, attach processed documents, and query chunks.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            {!selectedKbId ? (
              <EmptyState
                icon={<Database className="h-5 w-5" />}
                title="Select a Knowledge Base"
                description="Choose or create a knowledge base on the left to attach documents and run queries."
              />
            ) : (
              <>
                {/* Attached Documents Section */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-semibold flex items-center gap-1.5">
                      <span>Attached Documents ({attachedDocs.length})</span>
                      <Badge tone="success">{selectedKb?.name}</Badge>
                    </p>
                  </div>
                  <div className="studio-scroll max-h-36 overflow-y-auto space-y-1.5 rounded-lg border border-emerald-500/25 bg-emerald-500/5 p-2">
                    {attachedDocs.length === 0 ? (
                      <p className="px-2 py-2 text-xs text-[var(--muted-foreground)]">
                        No documents attached yet. Select documents below to attach them.
                      </p>
                    ) : (
                      attachedDocs.map((doc) => (
                        <div
                          key={doc.id}
                          className="flex items-center justify-between rounded-md border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-xs"
                        >
                          <span className="flex items-center gap-2 min-w-0">
                            <FileCheck2 className="h-3.5 w-3.5 shrink-0 text-emerald-500" />
                            <span className="truncate font-medium">{doc.title}</span>
                          </span>
                          <span className="flex items-center gap-2 shrink-0">
                            <span className="text-[var(--muted-foreground)]">
                              {doc.doc_type} · {doc.chunk_count} chunks
                            </span>
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-6 px-2 text-[11px] text-red-500 hover:text-red-400"
                              disabled={detachMut.isPending}
                              onClick={() => detachMut.mutate(doc.id)}
                              title="Detach from knowledge base"
                            >
                              <Unlink className="h-3 w-3" />
                              Detach
                            </Button>
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* Available Processed Documents Section */}
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-semibold">
                      Available Processed Documents ({availableDocs.length})
                    </p>
                    <Button
                      size="sm"
                      disabled={selectedDocIds.length === 0 || attachMut.isPending}
                      onClick={() => attachMut.mutate()}
                    >
                      Attach Selected ({selectedDocIds.length})
                    </Button>
                  </div>
                  <div className="studio-scroll max-h-40 overflow-y-auto space-y-1.5 rounded-lg border border-[var(--border)] p-2">
                    {availableDocs.length === 0 ? (
                      <p className="px-2 py-2 text-xs text-[var(--muted-foreground)]">
                        All processed documents in this project are already attached.
                      </p>
                    ) : (
                      availableDocs.map((doc) => {
                        const checked = selectedDocIds.includes(doc.id);
                        return (
                          <label
                            key={doc.id}
                            className="flex cursor-pointer items-center justify-between rounded px-2 py-1.5 text-xs hover:bg-[var(--surface-muted)]"
                          >
                            <span className="flex items-center gap-2 min-w-0">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) =>
                                  setSelectedDocIds((prev) =>
                                    e.target.checked
                                      ? [...prev, doc.id]
                                      : prev.filter((id) => id !== doc.id)
                                  )
                                }
                              />
                              <span className="truncate font-medium">{doc.title}</span>
                            </span>
                            <span className="shrink-0 text-[var(--muted-foreground)]">
                              {doc.doc_type} · {doc.chunk_count} chunks
                            </span>
                          </label>
                        );
                      })
                    )}
                  </div>
                </div>

                {/* Retrieval Tester */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (queryText.trim()) queryMut.mutate();
                  }}
                  className="flex gap-2"
                >
                  <Input
                    placeholder="Test retrieval query (e.g. compliance threshold or invoice total)..."
                    value={queryText}
                    onChange={(e) => setQueryText(e.target.value)}
                  />
                  <Button type="submit" disabled={queryMut.isPending}>
                    <Search className="h-3.5 w-3.5" />
                    {queryMut.isPending ? "Searching..." : "Retrieve"}
                  </Button>
                </form>

                {queryResult ? (
                  <div className="space-y-2.5">
                    <p className="text-xs font-semibold">
                      Retrieved Chunks & Citations ({queryResult.results.length})
                    </p>
                    {queryResult.results.length === 0 ? (
                      <p className="text-xs text-[var(--muted-foreground)]">
                        No matching chunks above similarity threshold. Attach ready documents first.
                      </p>
                    ) : (
                      queryResult.results.map((hit) => (
                        <div
                          key={hit.chunk_id}
                          className="rounded-lg border border-[var(--border)] bg-[var(--bg)] p-3 text-xs space-y-1.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-blue-400">
                              {hit.document_title} (chunk #{hit.chunk_index})
                            </span>
                            <div className="flex gap-1.5">
                              <Badge tone="info">score {hit.combined_score.toFixed(3)}</Badge>
                              <Badge tone="neutral">vec {hit.vector_score.toFixed(3)}</Badge>
                              <Badge tone="neutral">lex {hit.lexical_score.toFixed(3)}</Badge>
                            </div>
                          </div>
                          <p className="whitespace-pre-wrap text-[var(--foreground)]/90">
                            {hit.content}
                          </p>
                        </div>
                      ))
                    )}
                  </div>
                ) : null}
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
