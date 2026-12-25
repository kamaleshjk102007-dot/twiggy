"use client";

import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export function CheckoutButton({
  disabled,
  onClick,
  onNavigate,
  className,
  label = "Review order",
}: {
  disabled?: boolean;
  onClick?: () => void;
  /** Called when the link variant navigates (for example to close a drawer). */
  onNavigate?: () => void;
  className?: string;
  label?: string;
}) {
  if (onClick) {
    return (
      <Button className={cn("w-full", className)} size="lg" disabled={disabled} onClick={onClick}>
        {label} <ArrowRight aria-hidden />
      </Button>
    );
  }
  if (disabled) {
    return (
      <Button className={cn("w-full", className)} size="lg" disabled>
        {label} <ArrowRight aria-hidden />
      </Button>
    );
  }
  return (
    <Button asChild className={cn("w-full", className)} size="lg">
      <Link href="/cart" onClick={onNavigate}>
        {label} <ArrowRight aria-hidden />
      </Link>
    </Button>
  );
}
