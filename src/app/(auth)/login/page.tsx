"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircle } from "lucide-react";
import { loginSchema, type LoginValues } from "@/schemas/auth";
import { authApi } from "@/features/auth/api";
import { setToken } from "@/lib/auth/token";
import { useAuthStore } from "@/stores/auth-store";
import { useCartStore } from "@/stores/cart-store";
import { useGenieStore } from "@/stores/genie-store";
import { toast } from "@/stores/toast-store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label, FieldError } from "@/components/ui/label";
import { PasswordInput } from "@/components/auth/password-input";
import { USE_MOCK } from "@/lib/api/config";

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextPath = searchParams.get("next");
  const [formError, setFormError] = React.useState<string | null>(null);
  const setUser = useAuthStore((s) => s.setUser);
  const setAuthNavigating = useAuthStore((s) => s.setAuthNavigating);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  async function onSubmit(values: LoginValues) {
    setFormError(null);
    try {
      const res = await authApi.login(values);
      setToken(res.accessToken);
      // Never show conversations kept in this browser by a different session.
      useGenieStore.getState().clearAll();
      setAuthNavigating(true);
      setUser(res.user);
      void useCartStore.getState().load();
      toast.success(`Welcome back, ${res.user.fullName.split(" ")[0]}`);
      const safeNext = nextPath && nextPath.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";
      router.replace(safeNext);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Could not sign in. Try again.");
    }
  }

  return (
    <div>
      <h1 className="text-2xl font-semibold tracking-[-0.02em] text-foreground">Welcome back</h1>
      <p className="mt-1.5 text-sm text-muted-foreground">Sign in to continue to Twiggy.</p>

      {USE_MOCK && (
        <div className="mt-5 rounded-xl border border-border bg-surface p-3 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">Development mode.</span> Try{" "}
          <code className="rounded bg-muted px-1 py-0.5 text-foreground">demo@twiggy.app</code> /{" "}
          <code className="rounded bg-muted px-1 py-0.5 text-foreground">demo1234</code>
        </div>
      )}

      <form onSubmit={handleSubmit(onSubmit)} noValidate className="mt-6 space-y-4">
        {formError && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-danger/25 bg-danger-soft p-3 text-sm text-danger-text">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            <span>{formError}</span>
          </div>
        )}

        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            type="email"
            autoComplete="email"
            placeholder="you@example.com"
            aria-invalid={!!errors.email}
            aria-describedby={errors.email ? "email-error" : undefined}
            {...register("email")}
          />
          <FieldError id="email-error" message={errors.email?.message} />
        </div>

        <div className="space-y-1.5">
          <div className="flex items-center justify-between">
            <Label htmlFor="password">Password</Label>
            <Link href="/forgot-password" className="text-xs font-medium text-primary hover:underline">
              Forgot password?
            </Link>
          </div>
          <PasswordInput
            id="password"
            autoComplete="current-password"
            placeholder="Enter your password"
            aria-invalid={!!errors.password}
            aria-describedby={errors.password ? "password-error" : undefined}
            {...register("password")}
          />
          <FieldError id="password-error" message={errors.password?.message} />
        </div>

        <Button type="submit" size="lg" className="w-full" loading={isSubmitting}>
          {isSubmitting ? "Signing in…" : "Sign in"}
        </Button>
      </form>

      <p className="mt-6 text-center text-sm text-muted-foreground">
        New to Twiggy?{" "}
        <Link href="/signup" className="font-medium text-primary hover:underline">
          Create an account
        </Link>
      </p>
    </div>
  );
}

export default function LoginPage() {
  return (
    <React.Suspense fallback={null}>
      <LoginForm />
    </React.Suspense>
  );
}
