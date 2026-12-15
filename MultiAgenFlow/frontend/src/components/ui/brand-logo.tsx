import React from "react";
import { cn } from "@/lib/utils";

interface BrandLogoProps {
  size?: "sm" | "md";
  className?: string;
}

export function BrandLogo({ size = "sm", className }: BrandLogoProps) {
  const boxSize = size === "md" ? "h-8 w-8" : "h-7 w-7";
  const svgSize = size === "md" ? "h-4.5 w-4.5" : "h-4 w-4";

  return (
    <span
      className={cn(
        "flex shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-blue-600 via-blue-600 to-indigo-600 text-white shadow-sm",
        boxSize,
        className
      )}
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={svgSize}
        aria-hidden="true"
      >
        <path
          d="M12 5.2L6.2 16.5H17.8L12 5.2Z"
          stroke="currentColor"
          strokeWidth="1.75"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeOpacity="0.7"
        />
        <circle cx="12" cy="5.2" r="2.1" fill="currentColor" />
        <circle cx="6.2" cy="16.5" r="2.1" fill="currentColor" />
        <circle cx="17.8" cy="16.5" r="2.1" fill="currentColor" />
        <circle cx="12" cy="12.6" r="1.7" fill="currentColor" />
      </svg>
    </span>
  );
}
