"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Plus, Trash2 } from "lucide-react";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Skeleton,
} from "@/components/ui/primitives";
import { ApiClientError, apiKeysApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

const AVAILABLE_SCOPES = [
  "agent:read",
  "agent:write",
  "agent:execute",
  "workflow:read",
  "workflow:execute",
  "file:read",
  "file:write",
  "kb:read",
  "kb:write",
];

export default function ApiKeysPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);

  const keysQuery = useQuery({ queryKey: ["api-keys"], queryFn: apiKeysApi.list });
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["agent:read", "kb:read"]);
  const [createdKey, setCreatedKey] = useState<string | null>(null);

  const createMut = useMutation({
    mutationFn: apiKeysApi.create,
    onSuccess: (res) => {
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      setCreatedKey(res.raw_key);
      setName("");
      pushToast({ title: "API key created", variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to create API key",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const revokeMut = useMutation({
    mutationFn: apiKeysApi.revoke,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
      pushToast({ title: "API key revoked", variant: "info" });
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold">API Keys & Secrets</h2>
        <p className="text-xs text-[var(--muted-foreground)]">
          Issue least-privilege API keys hashed with SHA-256 for CI/CD and external integrations.
        </p>
      </div>

      {createdKey ? (
        <Card className="border-emerald-500/40 bg-emerald-500/5">
          <CardContent className="flex flex-wrap items-center justify-between gap-3 pt-5 text-xs">
            <div>
              <p className="font-semibold text-emerald-400">
                Save this secret now — it will never be shown again:
              </p>
              <code className="mt-1 block font-mono text-sm">{createdKey}</code>
            </div>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                navigator.clipboard.writeText(createdKey);
                pushToast({ title: "Copied to clipboard", variant: "info" });
              }}
            >
              <Copy className="h-3.5 w-3.5" />
              Copy Key
            </Button>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-blue-400" />
              Create API Key
            </CardTitle>
            <CardDescription>Select scoped permissions for this credential.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createMut.mutate({ name: name.trim(), scopes, expires_in_days: 90 });
              }}
              className="space-y-3"
            >
              <Input
                placeholder="Key Name (e.g. RAG Ingestion CI)"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <div className="grid grid-cols-2 gap-1.5 text-xs">
                {AVAILABLE_SCOPES.map((sc) => (
                  <label key={sc} className="flex items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={scopes.includes(sc)}
                      onChange={(e) =>
                        setScopes((prev) =>
                          e.target.checked ? [...prev, sc] : prev.filter((x) => x !== sc)
                        )
                      }
                    />
                    <span className="font-mono">{sc}</span>
                  </label>
                ))}
              </div>
              <Button type="submit" size="sm" className="w-full" disabled={createMut.isPending}>
                <Plus className="h-3.5 w-3.5" />
                Generate API Key
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Issued Keys ({keysQuery.data?.length || 0})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {keysQuery.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              keysQuery.data?.map((k) => (
                <div
                  key={k.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-[var(--border)] p-3 text-xs"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold">{k.name}</span>
                      <code className="font-mono text-[var(--muted-foreground)]">
                        {k.key_prefix}...
                      </code>
                      <Badge tone={k.revoked_at ? "danger" : "success"}>
                        {k.revoked_at ? "Revoked" : "Active"}
                      </Badge>
                    </div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {k.scopes.map((s) => (
                        <Badge key={s} tone="neutral">
                          {s}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  {!k.revoked_at ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-red-400"
                      onClick={() => revokeMut.mutate(k.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  ) : null}
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
