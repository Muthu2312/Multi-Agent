import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import FilesPage from "@/app/(platform)/files/page";
import KnowledgeBasesPage from "@/app/(platform)/knowledge-bases/page";
import { useUIStore } from "@/stores/ui-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/files",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/services/api", async () => {
  const actual = await vi.importActual<typeof import("@/services/api")>("@/services/api");
  return {
    ...actual,
    workspacesApi: {
      listProjects: vi.fn().mockResolvedValue([
        {
          id: "p1",
          tenant_id: "t1",
          workspace_id: "w1",
          name: "DocInt",
          slug: "docint",
          description: "",
          settings_json: {},
          status: "active",
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
    },
    filesApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "f1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          folder_path: "/specs",
          filename: "hardware.pdf",
          original_filename: "hardware.pdf",
          mime_type: "application/pdf",
          file_extension: ".pdf",
          size_bytes: 4096,
          checksum_sha256: "abc123",
          storage_bucket: "maf",
          storage_key: "tenants/t1/hardware.pdf",
          current_version: 1,
          processing_status: "ready",
          tags_json: [],
          metadata_json: {},
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
      upload: vi.fn(),
      versions: vi.fn().mockResolvedValue([]),
      jobs: vi.fn().mockResolvedValue([
        {
          id: "j1",
          file_id: "f1",
          status: "completed",
          current_stage: "MARK_AS_READY",
          attempt_count: 1,
          chunk_size: 800,
          chunk_overlap: 120,
          error_message: null,
          stage_history_json: [{ stage: "EXTRACT_CONTENT", status: "engine=granite_docling_v2", timestamp: "2026-12-20T00:00:00Z" }],
          started_at: null,
          completed_at: null,
          created_at: new Date().toISOString(),
        },
      ]),
      reprocess: vi.fn(),
      delete: vi.fn(),
      presignDownload: vi.fn(),
      downloadBlob: vi.fn(),
    },
    documentsApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "doc1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          file_id: "f1",
          title: "hardware.pdf",
          doc_type: "pdf",
          status: "ready",
          word_count: 250,
          chunk_count: 3,
          extraction_engine: "granite_docling_v2",
          model_version: "granite_docling_v2_500m",
          total_pages: 2,
          total_elements: 6,
          table_count: 1,
          processing_duration_ms: 420,
          artifact_key: "docling/doc1/extraction.json",
          extracted_metadata_json: {},
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
      extraction: vi.fn().mockResolvedValue({
        document_id: "doc1",
        title: "hardware.pdf",
        doc_type: "pdf",
        extraction_engine: "granite_docling_v2",
        model_version: "granite_docling_v2_500m",
        total_pages: 2,
        total_elements: 6,
        table_count: 1,
        processing_duration_ms: 420,
        artifact_key: "docling/doc1/extraction.json",
        markdown: "# Hardware Spec\n\nLaptop unit pricing.",
        doclang_xml: null,
        elements: [],
        tables: [
          {
            element_id: "el-tbl-1",
            page_number: 2,
            heading_hierarchy: ["Hardware Spec"],
            table: {
              headers: ["Product", "Quantity", "Price"],
              rows: [["Laptop", "2", "60000"]],
              num_rows: 1,
              num_cols: 3,
              markdown: "| Product | Quantity | Price |",
            },
          },
        ],
        metadata: {},
      }),
      chunks: vi.fn().mockResolvedValue([
        {
          id: "ch1",
          chunk_index: 0,
          content: "Laptop costs 60000 on page 2.",
          token_estimate: 8,
          page_number: 2,
          section_title: "Hardware Spec",
          heading_path_json: ["Hardware Spec"],
          element_type: "table",
          metadata_json: {},
        },
      ]),
    },
    knowledgeBasesApi: {
      list: vi.fn().mockResolvedValue([
        {
          id: "kb1",
          tenant_id: "t1",
          workspace_id: "w1",
          project_id: "p1",
          name: "Hardware KB",
          description: "Specs",
          embedding_provider: "local-hash-384",
          chunk_strategy: "structure_aware",
          chunk_size: 512,
          chunk_overlap: 64,
          top_k: 5,
          similarity_threshold: 0.05,
          rerank_enabled: true,
          status: "active",
          document_count: 1,
          document_ids: ["doc1"],
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
      ]),
      create: vi.fn(),
      attachDocuments: vi.fn(),
      detachDocument: vi.fn(),
      query: vi.fn(),
      delete: vi.fn(),
    },
    ragApi: {
      retrieve: vi.fn(),
      query: vi.fn().mockResolvedValue({
        query: "Laptop price?",
        answer: "Laptop price is 60000 [Source 1: hardware.pdf, Page 2].",
        grounded: true,
        insufficient_evidence: false,
        model_used: "gemini-2.5-flash",
        provider_used: "Gemini",
        citations: [
          {
            chunk_id: "ch1",
            document_id: "doc1",
            document_title: "hardware.pdf",
            file_id: "f1",
            chunk_index: 0,
            content: "| Product | Price |\n| Laptop | 60000 |",
            page_number: 2,
            section_title: "Hardware Spec",
            heading_path: ["Hardware Spec"],
            element_type: "table",
            vector_score: 0.85,
            lexical_score: 0.9,
            rrf_score: 0.95,
            rerank_score: 0.92,
            combined_score: 0.92,
            metadata_json: {},
          },
        ],
        retrieval_latency_ms: 12,
        rerank_latency_ms: 2,
        generation_latency_ms: 250,
        total_tokens: 95,
      }),
    },
  };
});

function withProviders(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

describe("Phase L Document Intelligence & Grounded RAG UI", () => {
  it("inspects Granite Docling V2 extracted tables and chunks on FilesPage", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<FilesPage />));

    const fileRow = await screen.findByText("hardware.pdf");
    fireEvent.click(fileRow);

    expect(await screen.findByText("granite_docling_v2")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Tables" }));
    expect(await screen.findByText("Laptop")).toBeInTheDocument();
    expect(screen.getByText("60000")).toBeInTheDocument();
    expect(screen.getByText("Page 2")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Chunks" }));
    expect(await screen.findByText(/Laptop costs 60000/)).toBeInTheDocument();
  });

  it("runs grounded RAG Q&A with page citations on KnowledgeBasesPage", async () => {
    useUIStore.setState({ activeWorkspaceId: "w1", activeProjectId: "p1" });
    render(withProviders(<KnowledgeBasesPage />));

    const kbBtn = await screen.findByText("Hardware KB");
    fireEvent.click(kbBtn);

    const input = screen.getByPlaceholderText(/Test retrieval query/i);
    fireEvent.change(input, { target: { value: "Laptop price?" } });
    fireEvent.click(screen.getByRole("button", { name: /Ask AI/i }));

    expect(await screen.findByText("Grounded RAG Answer")).toBeInTheDocument();
    expect(screen.getByText(/Laptop price is 60000/)).toBeInTheDocument();
    expect(screen.getByText("Page 2")).toBeInTheDocument();
    expect(screen.getByText(/Section: Hardware Spec/)).toBeInTheDocument();
  });
});
