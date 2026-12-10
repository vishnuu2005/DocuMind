import { create } from "zustand";
import type { OrganizationSummary, UserSummary } from "@/types/api";

interface AuthState {
  accessToken: string | null;
  user: UserSummary | null;
  activeOrganizationId: string | null;
  setSession: (token: string, user: UserSummary) => void;
  setActiveOrganizationId: (orgId: string) => void;
  setActiveOrganization: (org: OrganizationSummary) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  activeOrganizationId: null,
  setSession: (token, user) =>
    set({
      accessToken: token,
      user,
      activeOrganizationId: user.active_organization?.id ?? null,
    }),
  setActiveOrganizationId: (orgId) => set({ activeOrganizationId: orgId }),
  setActiveOrganization: (org) =>
    set((state) => ({
      activeOrganizationId: org.id,
      user: state.user ? { ...state.user, active_organization: org } : null,
    })),
  clearSession: () =>
    set({
      accessToken: null,
      user: null,
      activeOrganizationId: null,
    }),
}));
