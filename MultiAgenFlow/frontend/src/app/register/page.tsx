"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Building2, Sparkles } from "lucide-react";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { ApiClientError, authApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";
import { useUIStore } from "@/stores/ui-store";

export default function RegisterPage() {
  const router = useRouter();
  const setAuth = useAuthStore((s) => s.setAuth);
  const pushToast = useUIStore((s) => s.pushToast);

  const [tenantName, setTenantName] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await authApi.register({
        tenant_name: tenantName,
        tenant_slug: tenantSlug,
        full_name: fullName,
        email,
        password,
      });
      setAuth(res);
      pushToast({
        title: "Organization created",
        description: `${res.user.tenant_name} is ready.`,
        variant: "success",
      });
      router.replace("/dashboard");
    } catch (err) {
      const message = err instanceof ApiClientError ? err.message : "Registration failed.";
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
          <CardTitle className="text-lg">Create Enterprise Organization</CardTitle>
          <CardDescription>
            Provision an isolated tenant, default workspace, and administrator account.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleSubmit} className="space-y-3.5">
            <div>
              <label htmlFor="tenantName" className="mb-1 block text-xs font-medium">
                Organization Name
              </label>
              <Input
                id="tenantName"
                required
                value={tenantName}
                onChange={(e) => setTenantName(e.target.value)}
                placeholder="Acme AI Labs"
              />
            </div>
            <div>
              <label htmlFor="tenantSlug" className="mb-1 block text-xs font-medium">
                Organization Slug
              </label>
              <Input
                id="tenantSlug"
                required
                pattern="[a-z0-9-]+"
                value={tenantSlug}
                onChange={(e) => setTenantSlug(e.target.value.toLowerCase())}
                placeholder="acme-ai-labs"
              />
            </div>
            <div>
              <label htmlFor="fullName" className="mb-1 block text-xs font-medium">
                Administrator Name
              </label>
              <Input
                id="fullName"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Jane Doe"
              />
            </div>
            <div>
              <label htmlFor="email" className="mb-1 block text-xs font-medium">
                Work Email
              </label>
              <Input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="jane@acme.example"
              />
            </div>
            <div>
              <label htmlFor="password" className="mb-1 block text-xs font-medium">
                Password (min 10 chars)
              </label>
              <Input
                id="password"
                type="password"
                required
                minLength={10}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            {error ? (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-xs text-red-400">
                {error}
              </div>
            ) : null}

            <Button type="submit" className="w-full" disabled={loading}>
              <Building2 className="h-3.5 w-3.5" />
              {loading ? "Provisioning..." : "Create Organization"}
            </Button>

            <p className="text-center text-xs text-[var(--muted-foreground)]">
              Already registered?{" "}
              <Link href="/login" className="text-blue-400 hover:underline">
                Sign in
              </Link>
            </p>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
