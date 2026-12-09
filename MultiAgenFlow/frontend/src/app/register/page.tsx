"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Building2, Sparkles } from "lucide-react";
import { Button, Card, CardContent, CardDescription, CardHeader, CardTitle, Input } from "@/components/ui/primitives";
import { ApiClientError, authApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth-store";
import { useUIStore } from "@/stores/ui-store";

function toSlug(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export default function RegisterPage() {
  const router = useRouter();
  const setAuth = useAuthStore((s) => s.setAuth);
  const pushToast = useUIStore((s) => s.pushToast);

  const [tenantName, setTenantName] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [slugEdited, setSlugEdited] = useState(false);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleNameChange = (value: string) => {
    setTenantName(value);
    if (!slugEdited) {
      setTenantSlug(toSlug(value));
    }
  };

  const handleSlugChange = (value: string) => {
    setSlugEdited(true);
    setTenantSlug(value.toLowerCase().replace(/[^a-z0-9-]+/g, "-"));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    const normalizedSlug = toSlug(tenantSlug);
    if (normalizedSlug.length < 2) {
      setError("Organization Slug must contain at least 2 letters or numbers (e.g. my-org).");
      return;
    }
    setTenantSlug(normalizedSlug);
    setLoading(true);
    try {
      const res = await authApi.register({
        tenant_name: tenantName.trim(),
        tenant_slug: normalizedSlug,
        full_name: fullName.trim(),
        email: email.trim(),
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
                minLength={2}
                value={tenantName}
                onChange={(e) => handleNameChange(e.target.value)}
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
                onChange={(e) => handleSlugChange(e.target.value)}
                placeholder="acme-ai-labs"
              />
              <p className="mt-1 text-[11px] text-[var(--muted-foreground)]">
                Lowercase letters, numbers, and hyphens only (no dots or spaces).
              </p>
            </div>
            <div>
              <label htmlFor="fullName" className="mb-1 block text-xs font-medium">
                Administrator Name
              </label>
              <Input
                id="fullName"
                required
                minLength={2}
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
