import type { WorkflowNodeType } from "@/types/platform";

export const WORKFLOW_NODE_PALETTE: Array<{
  type: WorkflowNodeType;
  label: string;
  category: "Control Flow" | "AI & Agents" | "Data & RAG" | "Integrations & Safety";
  color: string;
}> = [
  { type: "start", label: "Start Node", category: "Control Flow", color: "#16a34a" },
  { type: "end", label: "End Node", category: "Control Flow", color: "#dc2626" },
  { type: "conditional_branch", label: "Conditional Branch", category: "Control Flow", color: "#f59e0b" },
  { type: "router", label: "Router", category: "Control Flow", color: "#f59e0b" },
  { type: "parallel_execution", label: "Parallel Execution", category: "Control Flow", color: "#0ea5e9" },
  { type: "merge", label: "Merge", category: "Control Flow", color: "#0ea5e9" },
  { type: "loop", label: "Loop", category: "Control Flow", color: "#8b5cf6" },
  { type: "retry", label: "Retry", category: "Control Flow", color: "#8b5cf6" },
  { type: "error_handler", label: "Error Handler", category: "Control Flow", color: "#ef4444" },
  { type: "agent", label: "Agent Node", category: "AI & Agents", color: "#2563eb" },
  { type: "supervisor", label: "Supervisor Node", category: "AI & Agents", color: "#4f46e5" },
  { type: "llm", label: "LLM Node", category: "AI & Agents", color: "#3b82f6" },
  { type: "file_input", label: "File Input", category: "Data & RAG", color: "#10b981" },
  { type: "document_parser", label: "Document Parser", category: "Data & RAG", color: "#10b981" },
  { type: "knowledge_retrieval", label: "Knowledge Retrieval", category: "Data & RAG", color: "#059669" },
  { type: "data_transformation", label: "Data Transformation", category: "Data & RAG", color: "#14b8a6" },
  { type: "mcp_tool", label: "MCP Tool", category: "Integrations & Safety", color: "#a855f7" },
  { type: "api_request", label: "API Request", category: "Integrations & Safety", color: "#a855f7" },
  { type: "code_execution", label: "Code Execution", category: "Integrations & Safety", color: "#ec4899" },
  { type: "guardrail", label: "First-Layer Guardrail", category: "Integrations & Safety", color: "#f97316" },
  { type: "human_approval", label: "Human Approval", category: "Integrations & Safety", color: "#eab308" },
];
