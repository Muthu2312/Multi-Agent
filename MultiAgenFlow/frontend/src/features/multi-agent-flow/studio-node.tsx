"use client";

import React from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";
import {
  ArrowRight,
  Bot,
  FileSpreadsheet,
  FileText,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Wand2,
} from "lucide-react";
import type { StudioNodeData, StudioNodeKind } from "./studio-graph";

function kindIcon(kind: StudioNodeKind) {
  switch (kind) {
    case "pdf":
      return FileText;
    case "guardrail":
      return ShieldCheck;
    case "summarizer":
      return Sparkles;
    case "extractor":
      return Bot;
    case "excel":
      return FileSpreadsheet;
    case "llm":
      return Wand2;
    case "transform":
      return SlidersHorizontal;
  }
}

export function StudioFlowNode({ id, data, selected }: NodeProps) {
  const nodeData = data as StudioNodeData;
  const Icon = kindIcon(nodeData.kind);
  const upstream = nodeData.upstreamLabels || [];

  return (
    <div
      style={{
        borderTopColor: selected ? nodeData.accent : "var(--border)",
        borderRightColor: selected ? nodeData.accent : "var(--border)",
        borderBottomColor: selected ? nodeData.accent : "var(--border)",
        borderLeftColor: nodeData.accent,
        boxShadow: selected
          ? `0 0 0 2px ${nodeData.accent}40, 0 8px 20px rgba(0,0,0,0.25)`
          : "0 4px 12px rgba(0,0,0,0.16)",
      }}
      className="group relative w-[230px] rounded-xl border border-l-4 bg-[var(--surface)] p-3 text-left text-[var(--foreground)] transition-shadow"
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-3 !w-3 !border-2 !border-[var(--surface)] !bg-slate-400 hover:!bg-blue-400"
      />

      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div
            style={{ backgroundColor: `${nodeData.accent}22`, color: nodeData.accent }}
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg"
          >
            <Icon className="h-3.5 w-3.5" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-xs font-semibold leading-tight">{nodeData.title}</p>
            <p className="truncate text-[10px] text-[var(--muted-foreground)]">
              {nodeData.subtitle}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-0.5 shrink-0">
          {nodeData.onConfigure ? (
            <button
              type="button"
              title="Configure node"
              aria-label={`Configure ${nodeData.title}`}
              onClick={(e) => {
                e.stopPropagation();
                nodeData.onConfigure?.(id);
              }}
              className="rounded p-1 text-[var(--muted-foreground)] opacity-0 transition-opacity hover:bg-blue-500/15 hover:text-blue-400 group-hover:opacity-100"
            >
              <Settings2 className="h-3 w-3" />
            </button>
          ) : null}
          {nodeData.onDelete ? (
            <button
              type="button"
              title="Remove node"
              aria-label={`Remove ${nodeData.title}`}
              onClick={(e) => {
                e.stopPropagation();
                nodeData.onDelete?.(id);
              }}
              className="rounded p-1 text-[var(--muted-foreground)] opacity-0 transition-opacity hover:bg-red-500/15 hover:text-red-400 group-hover:opacity-100"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          ) : null}
        </div>
      </div>

      <div className="mt-2.5 flex items-center justify-between gap-1 rounded-md bg-[var(--surface-muted)] px-2 py-1 text-[10px]">
        {upstream.length > 0 ? (
          <span className="flex items-center gap-1 truncate text-emerald-400">
            <ArrowRight className="h-2.5 w-2.5 shrink-0" />
            <span className="truncate">From: {upstream.join(", ")}</span>
          </span>
        ) : nodeData.kind === "pdf" ? (
          <span className="truncate text-sky-400">Entry Source</span>
        ) : (
          <span className="truncate text-amber-400">Connect previous node ←</span>
        )}

        {nodeData.execStatus ? (
          <span
            className={`shrink-0 rounded px-1.5 py-0.5 font-medium ${
              nodeData.execStatus === "completed"
                ? "bg-emerald-500/15 text-emerald-400"
                : nodeData.execStatus === "failed"
                  ? "bg-red-500/15 text-red-400"
                  : "bg-blue-500/15 text-blue-400"
            }`}
          >
            {nodeData.execStatus}
          </span>
        ) : null}
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="!h-3 !w-3 !border-2 !border-[var(--surface)] !bg-blue-500 hover:!bg-blue-400"
      />
    </div>
  );
}
