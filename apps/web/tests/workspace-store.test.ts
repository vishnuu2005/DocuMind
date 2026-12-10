import { beforeEach, describe, expect, it } from "vitest";
import { useWorkspaceStore } from "@/stores/workspace-store";

describe("useWorkspaceStore", () => {
  beforeEach(() => {
    useWorkspaceStore.getState().reset();
  });

  it("resets activeWorkspace and sidebarCollapsed to initial defaults", () => {
    useWorkspaceStore.getState().setActiveWorkspace({
      id: "ws-1",
      organization_id: "org-1",
      name: "Engineering",
      slug: "engineering",
      description: null,
      is_archived: false,
      require_approval: true,
      perm_epoch: 1,
      manifest_epoch: 1,
    });
    useWorkspaceStore.getState().toggleSidebar();

    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(true);
    useWorkspaceStore.getState().reset();

    expect(useWorkspaceStore.getState().activeWorkspace).toBeNull();
    expect(useWorkspaceStore.getState().sidebarCollapsed).toBe(false);
  });
});
