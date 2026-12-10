"use client";

import { useRouter } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { TokenResponse } from "@/types/api";

export function AuthGuard({ children }: { children: ReactNode }) {
  const router = useRouter();
  const accessToken = useAuthStore((s) => s.accessToken);
  const setSession = useAuthStore((s) => s.setSession);
  const [checking, setChecking] = useState(!accessToken);

  useEffect(() => {
    if (accessToken) {
      setChecking(false);
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const data = await apiFetch<TokenResponse>("/auth/refresh", {
          method: "POST",
          skipAuthRetry: true,
        });
        if (!cancelled) {
          setSession(data.access_token, data.user);
          setChecking(false);
        }
      } catch {
        if (!cancelled) {
          router.replace("/login");
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [accessToken, router, setSession]);

  if (checking) {
    return (
      <div className="flex min-h-[200px] items-center justify-center text-sm text-slate-600">
        Restoring session...
      </div>
    );
  }

  return <>{children}</>;
}
