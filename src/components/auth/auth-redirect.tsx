"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuthStore } from "@/stores/auth-store";

/** If the visitor already has a valid session, skip the auth screens. */
export function AuthRedirect() {
  const router = useRouter();
  const status = useAuthStore((s) => s.status);
  const authNavigating = useAuthStore((s) => s.authNavigating);
  const setAuthNavigating = useAuthStore((s) => s.setAuthNavigating);

  // Reset the navigation flag when the auth screens unmount after a successful redirect.
  useEffect(() => {
    return () => setAuthNavigating(false);
  }, [setAuthNavigating]);

  useEffect(() => {
    // Login/signup forms navigate themselves (for example signup to onboarding).
    if (status === "authenticated" && !authNavigating) router.replace("/");
  }, [status, authNavigating, router]);

  return null;
}
