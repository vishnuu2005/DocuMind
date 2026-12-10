"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { RoleGate } from "@/components/auth/role-gate";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Label } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { ApiClientError, apiFetch } from "@/lib/api-client";
import { useAuthStore } from "@/stores/auth-store";
import type { InvitationOut, OrganizationMemberOut } from "@/types/api";

export default function OrganizationSettingsPage() {
  const queryClient = useQueryClient();
  const orgId = useAuthStore((s) => s.activeOrganizationId);
  const accessToken = useAuthStore((s) => s.accessToken);
  const currentUserId = useAuthStore((s) => s.user?.id);
  const user = useAuthStore((s) => s.user);
  const setSession = useAuthStore((s) => s.setSession);

  const [orgName, setOrgName] = useState(user?.active_organization?.name ?? "");
  const [orgSavedMsg, setOrgSavedMsg] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"member" | "admin">("member");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user?.active_organization?.name) {
      setOrgName(user.active_organization.name);
    }
  }, [user?.active_organization?.name]);

  const {
    data: members = [],
    isLoading: membersLoading,
    isError: membersError,
  } = useQuery({
    queryKey: ["org-members", orgId],
    queryFn: () => apiFetch<OrganizationMemberOut[]>("/organizations/current/members"),
    enabled: Boolean(orgId && accessToken),
  });

  const {
    data: invitations = [],
    isLoading: invitationsLoading,
    isError: invitationsError,
  } = useQuery({
    queryKey: ["org-invitations", orgId],
    queryFn: () => apiFetch<InvitationOut[]>("/organizations/current/invitations"),
    enabled: Boolean(orgId && accessToken),
  });

  const sendInvite = useMutation({
    mutationFn: () =>
      apiFetch<InvitationOut>("/organizations/current/invitations", {
        method: "POST",
        body: JSON.stringify({ email: inviteEmail, org_role: inviteRole }),
      }),
    onSuccess: (created) => {
      setInviteEmail("");
      setError(null);
      setCopiedToken(false);
      setCreatedToken(created.invite_token ?? null);
      queryClient.invalidateQueries({ queryKey: ["org-invitations", orgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiClientError ? err.message : "Failed to send invitation");
    },
  });

  const revokeInvite = useMutation({
    mutationFn: (invitationId: string) =>
      apiFetch<void>(`/organizations/current/invitations/${invitationId}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-invitations", orgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiClientError ? err.message : "Failed to revoke invitation");
    },
  });

  const updateMember = useMutation({
    mutationFn: (vars: { userId: string; org_role?: "member" | "admin"; status?: "active" | "suspended" }) =>
      apiFetch<OrganizationMemberOut>(`/organizations/current/members/${vars.userId}`, {
        method: "PATCH",
        body: JSON.stringify({ org_role: vars.org_role, status: vars.status }),
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-members", orgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiClientError ? err.message : "Failed to update member");
    },
  });

  const removeMember = useMutation({
    mutationFn: (userId: string) =>
      apiFetch<void>(`/organizations/current/members/${userId}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      setError(null);
      queryClient.invalidateQueries({ queryKey: ["org-members", orgId] });
    },
    onError: (err) => {
      setError(err instanceof ApiClientError ? err.message : "Failed to remove member");
    },
  });

  const updateOrg = useMutation({
    mutationFn: (name: string) =>
      apiFetch<{ id: string; name: string; slug: string }>("/organizations/current", {
        method: "PATCH",
        body: JSON.stringify({ name }),
      }),
    onSuccess: (updated) => {
      setError(null);
      setOrgSavedMsg("Organization name updated.");
      if (accessToken && user && user.active_organization) {
        setSession(accessToken, {
          ...user,
          active_organization: { ...user.active_organization, name: updated.name },
        });
      }
    },
    onError: (err) => {
      setOrgSavedMsg(null);
      setError(err instanceof ApiClientError ? err.message : "Failed to update organization");
    },
  });

  return (
    <RoleGate
      allowedOrgRoles={["owner", "admin"]}
      fallback={<Alert variant="destructive">Organization admin access is required.</Alert>}
    >
      <div className="space-y-6">
        <h1 className="text-2xl font-bold text-slate-900">Organization & Members</h1>

        <Card>
          <CardHeader>
            <CardTitle>Organization Profile</CardTitle>
            <CardDescription>Update your organization display name.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (orgName.trim().length >= 2) {
                  updateOrg.mutate(orgName.trim());
                }
              }}
              className="flex flex-col gap-3 sm:flex-row sm:items-end"
            >
              <div className="flex-1 space-y-1.5">
                <Label htmlFor="org-name">Organization Name</Label>
                <Input
                  id="org-name"
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                  required
                />
              </div>
              <Button type="submit" disabled={updateOrg.isPending}>
                {updateOrg.isPending ? "Saving..." : "Save Organization"}
              </Button>
            </form>
            {orgSavedMsg && <Alert variant="success" className="mt-3">{orgSavedMsg}</Alert>}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Invite Team Member</CardTitle>
            <CardDescription>Generate a single-use invitation token for a colleague.</CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                sendInvite.mutate();
              }}
              className="flex flex-col gap-3 sm:flex-row sm:items-end"
            >
              <div className="flex-1 space-y-1.5">
                <Label htmlFor="invite-email">Email Address</Label>
                <Input
                  id="invite-email"
                  type="email"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="colleague@acme.com"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="invite-role">Role</Label>
                <select
                  id="invite-role"
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value as "member" | "admin")}
                  className="h-10 rounded-md border border-slate-300 bg-white px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                >
                  <option value="member">Member</option>
                  <option value="admin">Admin</option>
                </select>
              </div>
              <Button type="submit" disabled={sendInvite.isPending}>
                Create Invite
              </Button>
            </form>
            {error && <Alert variant="destructive" className="mt-3">{error}</Alert>}
            {createdToken && (
              <Alert variant="success" className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <span>
                  Invitation created. Single-use token:{" "}
                  <code className="font-mono">{createdToken}</code>
                </span>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    await navigator.clipboard?.writeText(createdToken);
                    setCopiedToken(true);
                  }}
                >
                  {copiedToken ? "Copied!" : "Copy Token"}
                </Button>
              </Alert>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Organization Members ({members.length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {membersError && <Alert variant="destructive">Failed to load organization members.</Alert>}
            {membersLoading && <p className="text-sm text-slate-500">Loading members...</p>}
            {!membersLoading && !membersError && members.length === 0 && (
              <p className="text-sm text-slate-500">No members found.</p>
            )}
            {members.map((m) => (
              <div
                key={m.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm"
              >
                <div>
                  <p className="font-medium text-slate-900">{m.full_name}</p>
                  <p className="text-xs text-slate-500">{m.email}</p>
                </div>
                <div className="flex items-center gap-2">
                  {m.org_role !== "owner" && m.user_id !== currentUserId ? (
                    <>
                      <select
                        aria-label={`Role for ${m.full_name}`}
                        value={m.org_role}
                        disabled={updateMember.isPending}
                        onChange={(e) =>
                          updateMember.mutate({
                            userId: m.user_id,
                            org_role: e.target.value as "member" | "admin",
                          })
                        }
                        className="h-8 rounded-md border border-slate-300 bg-white px-2 text-xs"
                      >
                        <option value="member">member</option>
                        <option value="admin">admin</option>
                      </select>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={updateMember.isPending}
                        onClick={() =>
                          updateMember.mutate({
                            userId: m.user_id,
                            status: m.status === "suspended" ? "active" : "suspended",
                          })
                        }
                      >
                        {m.status === "suspended" ? "Activate" : "Suspend"}
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={removeMember.isPending}
                        onClick={() => removeMember.mutate(m.user_id)}
                      >
                        Remove
                      </Button>
                    </>
                  ) : (
                    <Badge variant="secondary">{m.org_role}</Badge>
                  )}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Invitations ({invitations.length})</CardTitle>
          </CardHeader>
          <CardContent className="space-y-2">
            {invitationsError && <Alert variant="destructive">Failed to load invitations.</Alert>}
            {invitationsLoading && <p className="text-sm text-slate-500">Loading invitations...</p>}
            {!invitationsLoading && !invitationsError && invitations.length === 0 && (
              <p className="text-sm text-slate-500">No invitations sent yet.</p>
            )}
            {invitations.map((inv) => (
              <div
                key={inv.id}
                className="flex items-center justify-between rounded-md border border-slate-200 px-3 py-2 text-sm"
              >
                <span>{inv.email}</span>
                <div className="flex items-center gap-2">
                  <Badge variant={inv.status === "accepted" ? "success" : "default"}>{inv.status}</Badge>
                  {inv.status === "pending" && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={revokeInvite.isPending}
                      onClick={() => revokeInvite.mutate(inv.id)}
                    >
                      Revoke
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </RoleGate>
  );
}
