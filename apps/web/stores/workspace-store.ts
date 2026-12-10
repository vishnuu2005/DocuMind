import { create } from "zustand";
import type { WorkspaceOut } from "@/types/api";

interface WorkspaceState {
  activeWorkspace: WorkspaceOut | null;
  sidebarCollapsed: boolean;
  setActiveWorkspace: (workspace: WorkspaceOut | null) => void;
  toggleSidebar: () => void;
  reset: () => void;
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  activeWorkspace: null,
  sidebarCollapsed: false,
  setActiveWorkspace: (workspace) => set({ activeWorkspace: workspace }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  reset: () => set({ activeWorkspace: null, sidebarCollapsed: false }),
}));
