"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { CheckCircle2, ChevronRight, LogOut, ReceiptText, ShieldCheck, Sparkles } from "lucide-react";
import { ProfileForm } from "@/components/profile/profile-form";
import { PreferencesForm } from "@/components/profile/preferences-form";
import { AddressManager } from "@/components/profile/address-manager";
import { AccountConnections } from "@/components/profile/account-connections";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { ThemeSelector } from "@/components/theme/theme-toggle";
import { ALLERGEN_LABELS, DIETARY_OPTIONS } from "@/constants";
import { clearToken } from "@/lib/auth/token";
import { useAuthStore } from "@/stores/auth-store";
import { useCartStore } from "@/stores/cart-store";
import { useGenieStore } from "@/stores/genie-store";
import { initials, formatINR } from "@/lib/utils";
import type { User } from "@/types";

function ProfileContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const onboarding = searchParams.get("onboarding") === "1";
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const resetCart = useCartStore((s) => s.reset);

  function handleLogout() {
    clearToken();
    logout();
    resetCart();
    useGenieStore.getState().clearAll();
    router.replace("/login");
  }

  if (!user) {
    return (
      <div className="mx-auto max-w-[860px] space-y-4" role="status" aria-label="Loading profile">
        <Skeleton className="h-24 w-full rounded-2xl" />
        <Skeleton className="h-64 w-full rounded-2xl" />
        <Skeleton className="h-64 w-full rounded-2xl" />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[860px] space-y-5 pb-8">
      {onboarding && <OnboardingBanner />}

      <ProfileSummary user={user} />

      <Section title="Personal details" description="How we reach you and where we usually deliver.">
        <ProfileForm user={user} />
      </Section>

      <Section
        title="Food preferences"
        description="Genie uses these to filter dishes and verify safety before it recommends anything."
      >
        <PreferencesForm user={user} />
      </Section>

      <Section title="Delivery addresses" description="Manage saved addresses and pick your default.">
        <AddressManager user={user} />
      </Section>

      <Section title="Account connections" description="Manage the services connected to your Twiggy account.">
        <AccountConnections />
      </Section>

      <Section title="Account" description="Orders, session and sign out.">
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border p-3.5">
            <div>
              <p className="text-sm font-medium text-foreground">Appearance</p>
              <p className="text-xs text-muted-foreground">Light, dark or match your device</p>
            </div>
            <ThemeSelector />
          </div>

          <Link
            href="/orders"
            className="flex items-center gap-3 rounded-xl border border-border p-3.5 text-sm transition-colors hover:bg-muted"
          >
            <ReceiptText className="h-4 w-4 text-primary" aria-hidden />
            <span className="flex-1">
              <span className="block font-medium text-foreground">Previous orders</span>
              <span className="block text-xs text-muted-foreground">View history, track and reorder</span>
            </span>
            <ChevronRight className="h-4 w-4 text-muted-foreground" aria-hidden />
          </Link>

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border p-3.5">
            <div>
              <p className="text-sm font-medium text-foreground">Signed in as</p>
              <p className="text-xs text-muted-foreground">{user.email}</p>
            </div>
            <Button variant="outline" onClick={handleLogout}>
              <LogOut aria-hidden /> Sign out
            </Button>
          </div>
        </div>
      </Section>
    </div>
  );
}

function OnboardingBanner() {
  return (
    <div className="flex items-start gap-3 rounded-2xl border border-primary/25 bg-primary-soft p-4">
      <Sparkles className="mt-0.5 h-5 w-5 shrink-0 text-primary" aria-hidden />
      <div>
        <p className="text-sm font-semibold text-foreground">One last step</p>
        <p className="mt-0.5 text-sm text-primary-text">
          Add your dietary preference, allergens and budget below. Genie uses them to keep every
          recommendation safe and relevant.
        </p>
      </div>
    </div>
  );
}

function ProfileSummary({ user }: { user: User }) {
  const diet = DIETARY_OPTIONS.find((d) => d.value === user.dietaryPreference)?.label ?? user.dietaryPreference;
  return (
    <section className="rounded-2xl border border-border bg-surface p-5 shadow-card">
      <div className="flex items-center gap-4">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-foreground text-base font-semibold text-brand-foreground shadow-soft">
          {initials(user.fullName)}
        </span>
        <div className="min-w-0">
          <h1 className="truncate text-xl font-semibold tracking-[-0.02em] text-foreground">{user.fullName}</h1>
          <p className="truncate text-sm text-muted-foreground">
            {user.email}
            {user.city ? ` · ${user.city}` : ""}
          </p>
        </div>
      </div>
      <div className="mt-4 border-t border-border pt-4">
        <p className="mb-2 text-xs font-medium text-muted-foreground">What Genie knows about you</p>
        <div className="flex flex-wrap gap-1.5">
          <Badge variant="success">
            <CheckCircle2 className="h-3 w-3" aria-hidden /> {diet}
          </Badge>
          {user.allergens.length ? (
            user.allergens.map((a) => (
              <Badge key={a} variant="warning">
                Avoids {ALLERGEN_LABELS[a]}
              </Badge>
            ))
          ) : (
            <Badge>No allergens saved</Badge>
          )}
          <Badge variant="primary">Budget {formatINR(user.defaultBudget)}</Badge>
          {user.addresses.find((a) => a.isDefault) && (
            <Badge>
              <ShieldCheck className="h-3 w-3" aria-hidden /> {user.addresses.find((a) => a.isDefault)?.city}
            </Badge>
          )}
        </div>
      </div>
    </section>
  );
}

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-border bg-surface p-5 shadow-card sm:p-6">
      <h2 className="text-base font-semibold tracking-[-0.01em] text-foreground">{title}</h2>
      {description && <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

export default function ProfilePage() {
  return (
    <React.Suspense fallback={null}>
      <ProfileContent />
    </React.Suspense>
  );
}
