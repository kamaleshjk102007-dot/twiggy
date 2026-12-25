"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "@/components/ui/toast";
import { ThemeProvider } from "@/components/theme/theme-provider";
import { getToken, clearToken, isTokenExpired } from "@/lib/auth/token";
import { authApi } from "@/features/auth/api";
import { useAuthStore } from "@/stores/auth-store";
import { useCartStore } from "@/stores/cart-store";
import { toast } from "@/stores/toast-store";

export function Providers({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [queryClient] = React.useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: (failureCount, error) => {
              const status = (error as { status?: number })?.status;
              if (status && status >= 400 && status < 500) return false;
              return failureCount < 1;
            },
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  // Bootstrap session from the stored token
  React.useEffect(() => {
    let cancelled = false;
    const { setUser, setGuest } = useAuthStore.getState();
    const cart = useCartStore.getState();

    async function bootstrap() {
      const token = getToken();
      if (!token || isTokenExpired(token)) {
        clearToken();
        setGuest();
        return;
      }
      try {
        const user = await authApi.me();
        if (cancelled) return;
        setUser(user);
        void cart.load();
      } catch {
        if (cancelled) return;
        clearToken();
        setGuest();
      }
    }
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  // React to expired / rejected sessions from any API call
  React.useEffect(() => {
    function onUnauthorized() {
      const wasAuthed = useAuthStore.getState().status === "authenticated";
      useAuthStore.getState().logout();
      useCartStore.getState().reset();
      queryClient.clear();
      if (wasAuthed) {
        toast.error("Session expired", "Please sign in again to continue.");
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        router.replace(`/login?next=${next}`);
      }
    }
    window.addEventListener("twiggy:unauthorized", onUnauthorized);
    return () => window.removeEventListener("twiggy:unauthorized", onUnauthorized);
  }, [queryClient, router]);

  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        {children}
        <Toaster />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
