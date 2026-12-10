"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Label } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { ApiClientError, apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";

function AcceptInviteForm() {
  const router = useRouter();
  const params = useSearchParams();
  const accessToken = useAuthStore((s) => s.accessToken);
  const [token, setToken] = useState(params.get("token") ?? "");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const redirectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (redirectTimerRef.current !== null) {
        clearTimeout(redirectTimerRef.current);
      }
    };
  }, []);

  async function handleAccept(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await apiFetch("/invitations/accept", {
        method: "POST",
        body: JSON.stringify({ token }),
      });
      setSuccess(true);
      redirectTimerRef.current = setTimeout(() => router.push("/dashboard"), 600);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to accept invitation");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card className="w-full max-w-md">
      <CardHeader>
        <CardTitle>Accept Organization Invitation</CardTitle>
        <CardDescription>Join your team workspace using your invitation token.</CardDescription>
      </CardHeader>
      <CardContent>
        {!accessToken && (
          <Alert className="mb-4">
            Please{" "}
            <Link href="/login" className="font-medium text-blue-700 underline">
              sign in
            </Link>{" "}
            or{" "}
            <Link href="/register" className="font-medium text-blue-700 underline">
              create an account
            </Link>{" "}
            with the invited email address before accepting.
          </Alert>
        )}
        <form onSubmit={handleAccept} className="space-y-4">
          {error && <Alert variant="destructive">{error}</Alert>}
          {success && <Alert variant="success">Invitation accepted! Redirecting...</Alert>}
          <div className="space-y-1.5">
            <Label htmlFor="invite-token">Invitation Token</Label>
            <Input
              id="invite-token"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste invitation token"
              required
            />
          </div>
          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? "Accepting..." : "Accept Invitation"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export default function AcceptInvitePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <Suspense fallback={<div className="text-sm text-slate-600">Loading invitation...</div>}>
        <AcceptInviteForm />
      </Suspense>
    </main>
  );
}
