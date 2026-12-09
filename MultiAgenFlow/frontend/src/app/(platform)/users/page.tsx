"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Shield, UserPlus, Users } from "lucide-react";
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
import { ApiClientError, usersApi } from "@/services/api";
import { useUIStore } from "@/stores/ui-store";

export default function UsersPage() {
  const queryClient = useQueryClient();
  const pushToast = useUIStore((s) => s.pushToast);

  const usersQuery = useQuery({ queryKey: ["users"], queryFn: usersApi.listUsers });
  const rolesQuery = useQuery({ queryKey: ["roles"], queryFn: usersApi.listRoles });

  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [roleName, setRoleName] = useState("developer");

  const createUserMut = useMutation({
    mutationFn: usersApi.createUser,
    onSuccess: (u) => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      setEmail("");
      setFullName("");
      setPassword("");
      pushToast({ title: "User added", description: u.email, variant: "success" });
    },
    onError: (err) => {
      pushToast({
        title: "Failed to add user",
        description: err instanceof ApiClientError ? err.message : "Error",
        variant: "error",
      });
    },
  });

  const assignRoleMut = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: string }) =>
      usersApi.assignRole(userId, role),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["users"] });
      pushToast({ title: "Role assigned", variant: "success" });
    },
  });

  const assignableRoles = (rolesQuery.data || []).filter((r) => r.name !== "super_admin");

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-lg font-semibold">User Management & RBAC</h2>
        <p className="text-xs text-[var(--muted-foreground)]">
          Manage organization members, role grants, and permission boundaries.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <UserPlus className="h-4 w-4 text-blue-400" />
              Add Organization User
            </CardTitle>
            <CardDescription>Provision an account scoped to your tenant.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createUserMut.mutate({
                  email: email.trim(),
                  full_name: fullName.trim(),
                  password,
                  role_name: roleName,
                });
              }}
              className="space-y-3"
            >
              <Input
                placeholder="Full Name"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
              />
              <Input
                type="email"
                placeholder="user@company.com"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
              <Input
                type="password"
                placeholder="Initial Password (min 10 chars)"
                required
                minLength={10}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <select
                value={roleName}
                onChange={(e) => setRoleName(e.target.value)}
                className="h-9 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 text-sm"
              >
                {assignableRoles.map((r) => (
                  <option key={r.id} value={r.name}>
                    {r.name}
                  </option>
                ))}
              </select>
              <Button type="submit" size="sm" className="w-full" disabled={createUserMut.isPending}>
                Add User
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Users className="h-4 w-4 text-sky-400" />
              Tenant Users ({usersQuery.data?.length || 0})
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-2.5">
            {usersQuery.isLoading ? (
              <Skeleton className="h-32 w-full" />
            ) : (
              usersQuery.data?.map((u) => (
                <div
                  key={u.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--border)] p-3"
                >
                  <div>
                    <p className="text-sm font-medium">{u.full_name}</p>
                    <p className="text-xs text-[var(--muted-foreground)]">{u.email}</p>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {u.roles.map((r) => (
                        <Badge key={r} tone="info">
                          {r}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <select
                      defaultValue=""
                      onChange={(e) => {
                        if (e.target.value) {
                          assignRoleMut.mutate({ userId: u.id, role: e.target.value });
                          e.target.value = "";
                        }
                      }}
                      className="h-8 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-2 text-xs"
                    >
                      <option value="" disabled>
                        + Grant role
                      </option>
                      {assignableRoles.map((r) => (
                        <option key={r.id} value={r.name}>
                          {r.name}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      </div>

      {/* RBAC Matrix */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-emerald-400" />
            System RBAC Roles & Permissions
          </CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {rolesQuery.data?.map((role) => (
            <div key={role.id} className="rounded-lg border border-[var(--border)] p-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold">{role.name}</span>
                <Badge tone="neutral">{role.permissions.length} perms</Badge>
              </div>
              <p className="mt-1 text-[var(--muted-foreground)]">{role.description}</p>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
