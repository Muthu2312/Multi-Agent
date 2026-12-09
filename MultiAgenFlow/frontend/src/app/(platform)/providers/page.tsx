"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cpu, PlugZap, Plus, Trash2, XCircle } from "lucide-react";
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
    mutationFn: ({ pid }: { pid: string }) =>
      providersApi.addModel(pid, {
        model_name: modelName.trim(),
        display_name: displayName.trim() || modelName.trim(),
        model_type: modelType,
        context_window: ctxWindow,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["model-providers"] });
      setModelName("");
      setDisplayName("");
      pushToast({ title: "Model added", variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to add model",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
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
          Register pluggable LLM providers, encrypt API keys at rest, test upstream connections, and configure chat/embedding models.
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
              Test connectivity and register models for use in Agent Builder.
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
                          Test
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
                      <div className="flex items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--surface)] p-2 text-xs">
                        {probe.healthy ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
                        ) : (
                          <XCircle className="h-4 w-4 text-red-400 shrink-0" />
                        )}
                        <span className="truncate">{probe.detail}</span>
                      </div>
                    ) : null}

                    {/* Registered Models */}
                    <div className="flex flex-wrap gap-1.5">
                      {p.models.map((m) => (
                        <Badge key={m.id} tone="neutral">
                          {m.display_name} ({m.model_name}) · {m.model_type}
                        </Badge>
                      ))}
                      {p.models.length === 0 ? (
                        <span className="text-xs text-[var(--muted-foreground)]">
                          No models registered yet. Click &ldquo;+ Model&rdquo; to add one.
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
                          placeholder="Model ID (e.g. gpt-4.1-mini)"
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
