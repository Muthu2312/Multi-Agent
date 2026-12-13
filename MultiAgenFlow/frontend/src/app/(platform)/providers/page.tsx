"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cpu, PlugZap, Plus, Trash2, X, XCircle } from "lucide-react";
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
import { ApiClientError, providersApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";
import type { ProviderTestResult } from "@/types/platform";

const PROVIDER_TYPES = [
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "google_gemini", label: "Google Gemini" },
  { value: "azure_openai", label: "Azure OpenAI" },
  { value: "ollama", label: "Ollama (Local)" },
  { value: "vllm", label: "vLLM" },
  { value: "openai_compatible", label: "OpenAI-Compatible" },
];

export default function ModelProvidersPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);

  const providersQuery = useQuery({
    queryKey: ["model-providers"],
    queryFn: providersApi.list,
  });

  const [name, setName] = useState("");
  const [providerType, setProviderType] = useState("openai");
  const [baseUrl, setBaseUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [rpm, setRpm] = useState(60);

  const [selectedProviderId, setSelectedProviderId] = useState<string | null>(null);
  const [modelName, setModelName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [modelType, setModelType] = useState<"chat" | "embedding" | "rerank">("chat");
  const [ctxWindow, setCtxWindow] = useState(128000);
  const [modelFilter, setModelFilter] = useState("");
  const [testResults, setTestResults] = useState<Record<string, ProviderTestResult>>({});

  const createMut = useMutation({
    mutationFn: providersApi.create,
    onSuccess: (p) => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      setSelectedProviderId(p.id);
      setName("");
      setBaseUrl("");
      setApiKey("");
      pushToast({ title: "Provider registered", description: p.name, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to add provider",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const testMut = useMutation({
    mutationFn: providersApi.test,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      setTestResults((prev) => ({ ...prev, [res.provider_id]: res }));
      pushToast({
        title: res.healthy ? "Connection healthy" : "Connection failed",
        description: res.detail,
        variant: res.healthy ? "success" : "error",
      });
    },
  });

  const addModelMut = useMutation({
    mutationFn: ({ pid, mName, dName }: { pid: string; mName?: string; dName?: string }) =>
      providersApi.addModel(pid, {
        model_name: (mName ?? modelName).trim(),
        display_name: (dName ?? (displayName || mName || modelName)).trim(),
        model_type: modelType,
        context_window: ctxWindow,
      }),
    onSuccess: (m) => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      setModelName("");
      setDisplayName("");
      pushToast({ title: "Model added", description: m.model_name, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to add model",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const deleteModelMut = useMutation({
    mutationFn: ({ pid, mid }: { pid: string; mid: string }) =>
      providersApi.deleteModel(pid, mid),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      pushToast({ title: "Model removed", variant: "info" });
    },
  });

  const deleteMut = useMutation({
    mutationFn: providersApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      setSelectedProviderId(null);
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold">Model Providers</h2>
        <p className="text-xs text-[var(--muted-foreground)]">
          Register pluggable LLM providers, encrypt API keys at rest, discover models for your key, and configure chat/embedding models.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-blue-400" />
              Register LLM Provider
            </CardTitle>
            <CardDescription>
              API keys are encrypted server-side and never exposed back to the browser.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createMut.mutate({
                  name: name.trim(),
                  provider_type: providerType,
                  base_url: baseUrl.trim() || undefined,
                  api_key: apiKey.trim() || undefined,
                  rate_limit_rpm: rpm,
                });
              }}
              className="space-y-3"
            >
              <Input
                placeholder="Provider Name (e.g. Prod OpenAI)"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <select
                value={providerType}
                onChange={(e) => setProviderType(e.target.value)}
                className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
              >
                {PROVIDER_TYPES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
              <Input
                placeholder="Base URL (optional for OpenAI/Anthropic/Gemini)"
                value={baseUrl}
                onChange={(e) => setBaseUrl(e.target.value)}
              />
              <Input
                type="password"
                placeholder="API Key (optional for local Ollama)"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
              />
              <Input
                type="number"
                min={1}
                placeholder="Rate limit (RPM)"
                value={rpm}
                onChange={(e) => setRpm(Number(e.target.value))}
              />
              <Button type="submit" size="sm" className="w-full" disabled={createMut.isPending}>
                <Plus className="h-3.5 w-3.5" />
                Save Provider
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Configured Providers ({providersQuery.data?.length || 0})</CardTitle>
            <CardDescription>
              Click &ldquo;Test / List Models&rdquo; to discover all models available for your API key, then click any model to register it.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {providersQuery.isLoading ? (
              <Skeleton className="h-36 w-full" />
            ) : !providersQuery.data?.length ? (
              <EmptyState
                icon={<Cpu className="h-5 w-5" />}
                title="No LLM Providers Configured"
                description="Register OpenAI, Anthropic, Gemini, Azure, Ollama, or vLLM on the left."
              />
            ) : (
              providersQuery.data.map((p) => {
                const probe = testResults[p.id];
                const isSelected = selectedProviderId === p.id;
                const registeredNames = new Set(p.models.map((m) => m.model_name));
                const discoveredList = (probe?.discovered_models || []).filter((m) =>
                  modelFilter.trim()
                    ? m.toLowerCase().includes(modelFilter.toLowerCase())
                    : true
                );

                return (
                  <div
                    key={p.id}
                    className="rounded-xl border border-[var(--border)] bg-[var(--bg)] p-4 space-y-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-semibold">{p.name}</span>
                          <Badge tone="info">{p.provider_type}</Badge>
                          <Badge
                            tone={
                              p.last_health_status === "healthy"
                                ? "success"
                                : p.last_health_status === "unreachable"
                                ? "danger"
                                : "neutral"
                            }
                          >
                            {p.last_health_status}
                          </Badge>
                          {p.has_api_key ? (
                            <Badge tone="neutral">key: {p.key_hint}</Badge>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                          {p.base_url || "Default upstream endpoint"} · {p.rate_limit_rpm} RPM
                        </p>
                      </div>

                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => testMut.mutate(p.id)}
                          disabled={testMut.isPending}
                        >
                          <PlugZap className="h-3.5 w-3.5" />
                          Test / List Models
                        </Button>
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => setSelectedProviderId(isSelected ? null : p.id)}
                        >
                          + Model
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-red-400"
                          onClick={() => deleteMut.mutate(p.id)}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>

                    {probe ? (
                      <div className="rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 space-y-2.5 text-xs">
                        <div className="flex items-center gap-2">
                          {probe.healthy ? (
                            <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                          ) : (
                            <XCircle className="h-4 w-4 text-red-400 shrink-0" />
                          )}
                          <span>{probe.detail}</span>
                        </div>

                        {probe.discovered_models.length > 0 ? (
                          <div className="space-y-2 border-t border-[var(--border)] pt-2">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium text-[var(--muted-foreground)]">
                                Available Models for This API Key ({probe.discovered_models.length}) — click to add:
                              </span>
                              <Input
                                className="h-7 w-48 text-xs"
                                placeholder="Filter models..."
                                value={modelFilter}
                                onChange={(e) => setModelFilter(e.target.value)}
                              />
                            </div>
                            <div className="max-h-44 overflow-y-auto flex flex-wrap gap-1.5">
                              {discoveredList.map((mId) => {
                                const alreadyAdded = registeredNames.has(mId);
                                return (
                                  <button
                                    key={mId}
                                    type="button"
                                    disabled={alreadyAdded || addModelMut.isPending}
                                    onClick={() =>
                                      addModelMut.mutate({
                                        pid: p.id,
                                        mName: mId,
                                        dName: mId,
                                      })
                                    }
                                    className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-mono transition-colors ${
                                      alreadyAdded
                                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300 cursor-default"
                                        : "border-[var(--border)] bg-[var(--bg)] hover:border-blue-500/60 hover:text-blue-300 cursor-pointer"
                                    }`}
                                  >
                                    <span>{mId}</span>
                                    {alreadyAdded ? (
                                      <CheckCircle2 className="h-3 w-3 text-emerald-400" />
                                    ) : (
                                      <Plus className="h-3 w-3 text-blue-400" />
                                    )}
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    {/* Registered Models */}
                    <div className="flex flex-wrap gap-1.5">
                      {p.models.map((m) => (
                        <Badge key={m.id} tone="neutral" className="pr-1.5">
                          <span>
                            {m.display_name} ({m.model_name}) · {m.model_type}
                          </span>
                          <button
                            type="button"
                            onClick={() => deleteModelMut.mutate({ pid: p.id, mid: m.id })}
                            className="ml-1 rounded p-0.5 hover:bg-red-500/20 hover:text-red-400 cursor-pointer"
                            title="Remove model"
                            aria-label={`Remove ${m.model_name}`}
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </Badge>
                      ))}
                      {p.models.length === 0 ? (
                        <span className="text-xs text-[var(--muted-foreground)]">
                          No models registered yet. Click &ldquo;Test / List Models&rdquo; or &ldquo;+ Model&rdquo;.
                        </span>
                      ) : null}
                    </div>

                    {isSelected ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          addModelMut.mutate({ pid: p.id });
                        }}
                        className="grid gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-3 sm:grid-cols-4"
                      >
                        <Input
                          placeholder="Model ID (e.g. gemini-3.5-flash-lite)"
                          required
                          value={modelName}
                          onChange={(e) => setModelName(e.target.value)}
                        />
                        <Input
                          placeholder="Display Name"
                          value={displayName}
                          onChange={(e) => setDisplayName(e.target.value)}
                        />
                        <select
                          value={modelType}
                          onChange={(e) =>
                            setModelType(e.target.value as "chat" | "embedding" | "rerank")
                          }
                          className="h-9 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                        >
                          <option value="chat">chat</option>
                          <option value="embedding">embedding</option>
                          <option value="rerank">rerank</option>
                        </select>
                        <div className="flex gap-1.5">
                          <Input
                            type="number"
                            value={ctxWindow}
                            onChange={(e) => setCtxWindow(Number(e.target.value))}
                            title="Context Window"
                          />
                          <Button type="submit" size="sm">
                            Add
                          </Button>
                        </div>
                      </form>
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
