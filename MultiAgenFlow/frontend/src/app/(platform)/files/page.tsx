"use client";

import React, { useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  FileText,
  History,
  Layers,
  RefreshCw,
  Search,
  Table2,
  Trash2,
  UploadCloud,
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
import { ApiClientError, documentsApi, filesApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

const ACTIVE_PROCESSING_STATUSES = new Set([
  "queued",
  "pending",
  "processing",
  "validating",
  "extracting",
  "chunking",
  "embedding",
  "indexing",
  "running",
]);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function FilesPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);
  const { activeWorkspaceId, activeProjectId, projects } = useProjectScope();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [search, setSearch] = useState("");
  const [folderPath, setFolderPath] = useState("/");
  const [tagsText, setTagsText] = useState("");
  const [selectedFileId, setSelectedFileId] = useState<string | null>(null);
  const [inspectorTab, setInspectorTab] = useState<
    "pipeline" | "extraction" | "tables" | "chunks" | "versions"
  >("pipeline");
  const [chunkFilter, setChunkFilter] = useState<string>("");
  const [dragActive, setDragActive] = useState(false);

  const filesQuery = useQuery({
    queryKey: ["files", activeProjectId, search],
    queryFn: () =>
      filesApi.list({
        project_id: activeProjectId || undefined,
        search: search.trim() || undefined,
      }),
    enabled: Boolean(activeProjectId),
    refetchInterval: (query) =>
      query.state.data?.some((f) => ACTIVE_PROCESSING_STATUSES.has(f.processing_status))
        ? 4000
        : false,
  });

  const jobsQuery = useQuery({
    queryKey: ["file-jobs", selectedFileId],
    queryFn: () => filesApi.jobs(selectedFileId!),
    enabled: Boolean(selectedFileId),
    refetchInterval: (query) =>
      query.state.data?.some((j) => ACTIVE_PROCESSING_STATUSES.has(j.status))
        ? 3000
        : false,
  });

  const versionsQuery = useQuery({
    queryKey: ["file-versions", selectedFileId],
    queryFn: () => filesApi.versions(selectedFileId!),
    enabled: Boolean(selectedFileId),
  });

  const docsQuery = useQuery({
    queryKey: ["documents", activeProjectId],
    queryFn: () => documentsApi.list(activeProjectId || undefined),
    enabled: Boolean(activeProjectId),
    refetchInterval: (query) =>
      query.state.data?.some((d) => ACTIVE_PROCESSING_STATUSES.has(d.status))
        ? 5000
        : false,
  });

  const selectedDoc = (docsQuery.data || []).find((d) => d.file_id === selectedFileId) || null;

  const extractionQuery = useQuery({
    queryKey: ["doc-extraction", selectedDoc?.id],
    queryFn: () => documentsApi.extraction(selectedDoc!.id, false),
    enabled: Boolean(selectedDoc?.id) && (inspectorTab === "extraction" || inspectorTab === "tables"),
  });

  const chunksQuery = useQuery({
    queryKey: ["doc-chunks", selectedDoc?.id, chunkFilter],
    queryFn: () =>
      documentsApi.chunks(selectedDoc!.id, {
        limit: 50,
        element_type: chunkFilter || undefined,
      }),
    enabled: Boolean(selectedDoc?.id) && inspectorTab === "chunks",
  });

  const uploadMut = useMutation({
    mutationFn: async (filesList: File[]) => {
      if (!activeWorkspaceId || !activeProjectId) {
        throw new Error("Please select or create a workspace and project first.");
      }
      const tags = tagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      for (const f of filesList) {
        const fd = new FormData();
        fd.append("workspace_id", activeWorkspaceId);
        fd.append("project_id", activeProjectId);
        fd.append("folder_path", folderPath || "/");
        fd.append("tags_json", JSON.stringify(tags));
        fd.append("process_async", "true");
        fd.append("file", f);
        await filesApi.upload(fd);
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["files"] });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      pushToast({
        title: "Upload queued",
        description: "Stored in MinIO and submitted to Celery processing pipeline.",
        variant: "success",
      });
    },
    onError: (err) => {
      pushToast({
        title: "Upload failed",
        description: err instanceof ApiClientError ? err.message : String(err),
        variant: "error",
      });
    },
  });

  const reprocessMut = useMutation({
    mutationFn: (id: string) => filesApi.reprocess(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["files"] });
      queryClient.invalidateQueries({ queryKey: ["file-jobs"] });
      pushToast({ title: "Reprocessing queued", variant: "info" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => filesApi.delete(id),
    onSuccess: () => {
      setSelectedFileId(null);
      queryClient.invalidateQueries({ queryKey: ["files"] });
      queryClient.invalidateQueries({ queryKey: ["documents"] });
      pushToast({ title: "File deleted", variant: "info" });
    },
  });

  const handleFilesDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragActive(false);
    const list = Array.from(e.dataTransfer.files);
    if (list.length > 0) uploadMut.mutate(list);
  };

  if (!activeProjectId && projects.length === 0) {
    return (
      <EmptyState
        icon={<FileText className="h-5 w-5" />}
        title="No Active Project"
        description="Create a project in Projects / Workspaces before uploading files."
        action={
          <Link href="/workspaces">
            <Button size="sm">Go to Projects / Workspaces</Button>
          </Link>
        }
      />
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">File Management</h2>
          <p className="text-xs text-[var(--muted-foreground)]">
            MinIO object storage, versioning, security scan, and 11-stage Celery ingestion pipeline.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-[var(--muted-foreground)]" />
            <Input
              className="pl-8 w-56"
              placeholder="Search filenames..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
      </div>

      {/* Upload Dropzone */}
      <Card>
        <CardContent className="pt-5 space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              placeholder="Folder path (e.g. /contracts)"
              value={folderPath}
              onChange={(e) => setFolderPath(e.target.value)}
            />
            <Input
              placeholder="Tags (comma-separated, e.g. finance, q4)"
              value={tagsText}
              onChange={(e) => setTagsText(e.target.value)}
            />
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={handleFilesDrop}
            onClick={() => fileInputRef.current?.click()}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 text-center transition-colors ${
              dragActive
                ? "border-blue-500 bg-blue-500/10"
                : "border-[var(--border)] hover:border-blue-500/50"
            }`}
          >
            <UploadCloud className="mb-2 h-8 w-8 text-blue-400" />
            <p className="text-sm font-medium">
              {uploadMut.isPending
                ? "Uploading to MinIO & queueing pipeline..."
                : "Drag and drop files here, or click to select"}
            </p>
            <p className="mt-1 text-xs text-[var(--muted-foreground)]">
              Supports PDF, DOCX, TXT, MD, CSV, XLSX, JSON, XML, HTML, PPTX, PNG/JPG/WEBP/TIFF
            </p>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="hidden"
              onChange={(e) => {
                const list = Array.from(e.target.files || []);
                if (list.length > 0) uploadMut.mutate(list);
                e.target.value = "";
              }}
            />
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Files Table */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Project Files ({filesQuery.data?.length || 0})</CardTitle>
            <CardDescription>Click a file to inspect its processing pipeline and versions.</CardDescription>
          </CardHeader>
          <CardContent>
            {filesQuery.isLoading ? (
              <Skeleton className="h-40 w-full" />
            ) : !filesQuery.data?.length ? (
              <EmptyState
                icon={<FileText className="h-5 w-5" />}
                title="No files uploaded yet"
                description="Upload documents above to store them in MinIO and extract chunks."
              />
            ) : (
              <div className="space-y-2">
                {filesQuery.data.map((f) => (
                  <div
                    key={f.id}
                    onClick={() => setSelectedFileId(f.id)}
                    className={`flex cursor-pointer items-center justify-between gap-3 rounded-lg border p-3 transition-colors ${
                      selectedFileId === f.id
                        ? "border-blue-500/50 bg-blue-600/10"
                        : "border-[var(--border)] hover:bg-[var(--surface-muted)]"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="truncate text-sm font-medium">{f.filename}</span>
                        <Badge tone="neutral">v{f.current_version}</Badge>
                        <Badge
                          tone={
                            f.processing_status === "ready"
                              ? "success"
                              : f.processing_status === "failed"
                              ? "danger"
                              : "warning"
                          }
                        >
                          {f.processing_status}
                        </Badge>
                      </div>
                      <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                        {f.folder_path} · {formatBytes(f.size_bytes)} · {f.mime_type}
                      </p>
                    </div>
                    <div className="flex items-center gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        title="Download"
                        onClick={(e) => {
                          e.stopPropagation();
                          filesApi.downloadBlob(f.id, f.filename);
                        }}
                      >
                        <Download className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        title="Reprocess"
                        onClick={(e) => {
                          e.stopPropagation();
                          reprocessMut.mutate(f.id);
                        }}
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        title="Delete"
                        className="text-red-400"
                        onClick={(e) => {
                          e.stopPropagation();
                          deleteMut.mutate(f.id);
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {/* Pipeline & Versions Inspector */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <History className="h-4 w-4 text-sky-400" />
              Document Intelligence Inspector
            </CardTitle>
            <CardDescription>
              Granite Docling V2 extraction, tables, structure-aware chunks, and versions.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4 text-xs">
            {!selectedFileId ? (
              <p className="text-[var(--muted-foreground)]">Select a file to inspect details.</p>
            ) : (
              <>
                <div className="grid grid-cols-5 gap-1 rounded-lg bg-[var(--surface-muted)] p-1 text-[11px]">
                  {[
                    { key: "pipeline", label: "Status" },
                    { key: "extraction", label: "Text" },
                    { key: "tables", label: "Tables" },
                    { key: "chunks", label: "Chunks" },
                    { key: "versions", label: "Versions" },
                  ].map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      onClick={() => setInspectorTab(t.key as typeof inspectorTab)}
                      className={`rounded-md py-1 font-medium transition-colors ${
                        inspectorTab === t.key
                          ? "bg-blue-600 text-white"
                          : "text-[var(--muted-foreground)] hover:text-[var(--foreground)]"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>

                {selectedDoc ? (
                  <div className="flex flex-wrap gap-1.5">
                    {selectedDoc.extraction_engine ? (
                      <Badge tone="info">{selectedDoc.extraction_engine}</Badge>
                    ) : null}
                    <Badge tone="neutral">{selectedDoc.total_pages ?? 0} pages</Badge>
                    <Badge tone="neutral">{selectedDoc.table_count ?? 0} tables</Badge>
                    <Badge tone="neutral">{selectedDoc.chunk_count} chunks</Badge>
                  </div>
                ) : null}

                {inspectorTab === "pipeline" ? (
                  <div>
                    <p className="mb-1.5 font-semibold">Latest Processing Job</p>
                    {jobsQuery.data?.[0] ? (
                      <div className="space-y-2 rounded-lg bg-[var(--surface-muted)] p-2.5">
                        <div className="flex items-center justify-between">
                          <span>Stage: {jobsQuery.data[0].current_stage}</span>
                          <Badge
                            tone={
                              jobsQuery.data[0].status === "completed"
                                ? "success"
                                : jobsQuery.data[0].status === "failed"
                                ? "danger"
                                : "info"
                            }
                          >
                            {jobsQuery.data[0].status}
                          </Badge>
                        </div>
                        {jobsQuery.data[0].error_message ? (
                          <p className="text-red-400">{jobsQuery.data[0].error_message}</p>
                        ) : null}
                        <div className="max-h-44 overflow-y-auto space-y-1 pt-1">
                          {jobsQuery.data[0].stage_history_json.map((st, idx) => (
                            <div key={idx} className="flex justify-between text-[11px]">
                              <span className="font-mono">{st.stage}</span>
                              <span className="text-[var(--muted-foreground)]">{st.status}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : (
                      <Skeleton className="h-20 w-full" />
                    )}
                  </div>
                ) : null}

                {inspectorTab === "extraction" ? (
                  <div className="space-y-2">
                    {!selectedDoc ? (
                      <p className="text-[var(--muted-foreground)]">Document extraction not ready yet.</p>
                    ) : extractionQuery.isLoading ? (
                      <Skeleton className="h-32 w-full" />
                    ) : (
                      <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border)] bg-[var(--bg)] p-2.5 text-[11px]">
                        {extractionQuery.data?.markdown || "No markdown extracted."}
                      </pre>
                    )}
                  </div>
                ) : null}

                {inspectorTab === "tables" ? (
                  <div className="space-y-3 max-h-72 overflow-y-auto">
                    {!selectedDoc ? (
                      <p className="text-[var(--muted-foreground)]">Document not ready yet.</p>
                    ) : extractionQuery.isLoading ? (
                      <Skeleton className="h-32 w-full" />
                    ) : !extractionQuery.data?.tables?.length ? (
                      <p className="text-[var(--muted-foreground)]">No structured tables found.</p>
                    ) : (
                      extractionQuery.data.tables.map((t, idx) => (
                        <div key={t.element_id || idx} className="rounded-lg border border-[var(--border)] p-2 space-y-1.5">
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="flex items-center gap-1 font-semibold">
                              <Table2 className="h-3 w-3 text-purple-400" />
                              Table {idx + 1}
                            </span>
                            {t.page_number ? <Badge tone="info">Page {t.page_number}</Badge> : null}
                          </div>
                          <div className="overflow-x-auto">
                            <table className="w-full border-collapse text-[11px]">
                              {t.table.headers.length ? (
                                <thead>
                                  <tr className="border-b border-[var(--border)] bg-[var(--surface-muted)]">
                                    {t.table.headers.map((h, hi) => (
                                      <th key={hi} className="px-2 py-1 text-left font-semibold">
                                        {h}
                                      </th>
                                    ))}
                                  </tr>
                                </thead>
                              ) : null}
                              <tbody>
                                {t.table.rows.slice(0, 10).map((row, ri) => (
                                  <tr key={ri} className="border-b border-[var(--border)]/50">
                                    {row.map((cell, ci) => (
                                      <td key={ci} className="px-2 py-1">
                                        {cell}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                ) : null}

                {inspectorTab === "chunks" ? (
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1 font-semibold">
                        <Layers className="h-3.5 w-3.5 text-emerald-400" />
                        Chunks ({chunksQuery.data?.length || 0})
                      </span>
                      <select
                        aria-label="Filter chunks by element type"
                        value={chunkFilter}
                        onChange={(e) => setChunkFilter(e.target.value)}
                        className="rounded border border-[var(--border)] bg-[var(--surface-muted)] px-2 py-1 text-[11px]"
                      >
                        <option value="">All types</option>
                        <option value="table">Tables</option>
                        <option value="paragraph">Paragraphs</option>
                        <option value="formula">Formulas</option>
                        <option value="code">Code</option>
                        <option value="section">Sections</option>
                      </select>
                    </div>
                    <div className="max-h-64 overflow-y-auto space-y-2">
                      {chunksQuery.isLoading ? (
                        <Skeleton className="h-24 w-full" />
                      ) : !chunksQuery.data?.length ? (
                        <p className="text-[var(--muted-foreground)]">No chunks indexed yet.</p>
                      ) : (
                        chunksQuery.data.map((ch) => (
                          <div key={ch.id} className="rounded-lg border border-[var(--border)] p-2 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Badge tone="neutral">#{ch.chunk_index}</Badge>
                              {ch.element_type ? <Badge tone="info">{ch.element_type}</Badge> : null}
                              {ch.page_number ? <Badge tone="success">Page {ch.page_number}</Badge> : null}
                              {ch.section_title ? (
                                <span className="truncate text-[10px] text-[var(--muted-foreground)]">
                                  {ch.section_title}
                                </span>
                              ) : null}
                            </div>
                            <p className="whitespace-pre-wrap text-[11px]">{ch.content}</p>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                ) : null}

                {inspectorTab === "versions" ? (
                  <div>
                    <p className="mb-1.5 font-semibold">
                      Versions ({versionsQuery.data?.length || 0})
                    </p>
                    <div className="space-y-1.5">
                      {versionsQuery.data?.map((v) => (
                        <div
                          key={v.id}
                          className="rounded-lg border border-[var(--border)] p-2"
                        >
                          <div className="flex justify-between font-medium">
                            <span>Version {v.version_number}</span>
                            <span>{formatBytes(v.size_bytes)}</span>
                          </div>
                          <p className="mt-0.5 truncate font-mono text-[10px] text-[var(--muted-foreground)]">
                            sha256: {v.checksum_sha256}
                          </p>
                        </div>
                      ))}
                    </div>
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
