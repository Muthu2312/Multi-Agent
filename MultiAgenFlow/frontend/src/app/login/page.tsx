"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Lock, Sparkles } from "lucide-react";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { ApiClientError, authApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";
import { useUIStore } from "@/stores/ui-store";

export default function LoginPage() {
  const router = useRouter();
  const setAuth = useAuthStore((s) => s.setAuth);
  const pushToast = useUIStore((s) => s.pushToast);

  const [email, setEmail] = useState("admin@multiagentflow.dev");
  const [password, setPassword] = useState("ChangeMe!12345");
  const [tenantSlug, setTenantSlug] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await authApi.login({
        email,
        password,
        tenant_slug: tenantSlug.trim() || undefined,
      });
      setAuth(res);
      pushToast({ title: "Welcome back", description: res.user.email, variant: "success" });
      router.replace("/dashboard");
    } catch (err) {
      const message = err instanceof ApiClientError ? err.message : "Unable to sign in.";
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg)] p-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <div className="mb-3 flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white">
              <Sparkles className="h-4 w-4" />
            </span>
            <span className="text-base font-semibold">MultiAgentFlow</span>
          </div>
          <CardTitle className="text-lg">Sign in to your organization</CardTitle>
          <CardDescription>
            Authenticate with your enterprise account to access agents, workflows, and execution traces.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="email" className="mb-1.5 block text-xs font-medium">
                Email
              </label>
              <Input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
              />
            </div>

            <div>
              <label htmlFor="password" className="mb-1.5 block text-xs font-medium">
                Password
              </label>
              <Input
                id="password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            <div>
              <label htmlFor="tenantSlug" className="mb-1.5 block text-xs font-medium">
                Organization Slug (optional)
              </label>
              <Input
                id="tenantSlug"
                value={tenantSlug}
                onChange={(e) => setTenantSlug(e.target.value)}
                placeholder="default-org"
              />
            </div>

            {error ? (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-xs text-red-400">
                {error}
              </div>
            ) : null}

            <Button type="submit" className="w-full" disabled={loading}>
              <Lock className="h-3.5 w-3.5" />
              {loading ? "Signing in..." : "Sign In"}
            </Button>

            <p className="text-center text-xs text-[var(--muted-foreground)]">
              New organization?{" "}
              <Link href="/register" className="text-blue-400 hover:underline">
                Create tenant workspace
              </Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
