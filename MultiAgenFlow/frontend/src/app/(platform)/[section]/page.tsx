"use client";

import React from "react";
import { useParams } from "next/navigation";
import { Layers } from "lucide-react";
import { PRIMARY_NAVIGATION } from "@/components/layout/navigation";
import { Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState } from "@/components/ui/primitives";

export default function PlatformSectionPage() {
  const params = useParams<{ section: string }>();
  const section = params?.section || "";
  const navItem = PRIMARY_NAVIGATION.find((item) => item.key === section);

  if (!navItem) {
    return (
      <EmptyState
        icon={<Layers className="h-5 w-5" />}
        title="Module Not Found"
        description={`No platform route registered for "/${section}".`}
      />
    );
  }

  const Icon = navItem.icon;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-600/15 text-blue-400">
                <Icon className="h-5 w-5" />
              </div>
              <div>
                <CardTitle className="text-base">{navItem.label}</CardTitle>
                <CardDescription>{navItem.description}</CardDescription>
              </div>
            </div>
            <Badge tone="info">Scheduled: {navItem.phase}</Badge>
          </div>
        </CardHeader>
        <CardContent>
          <EmptyState
            icon={<Icon className="h-5 w-5" />}
            title={`${navItem.label} Ready for ${navItem.phase}`}
            description="Phase 1 foundation (authenticated shell, RBAC, navigation, and theme system) is active. Domain endpoints and interactive studio controls for this module are scheduled in the implementation roadmap."
          />
        </CardContent>
      </Card>
    </div>
  );
}
