import { ref, type Ref } from "vue";
import { useRouter } from "vue-router";

import { isPaletteOpenInNewTab } from "@/lib/paletteNavigate";
import {
  credentialResources,
  dashboardResources,
  dataTableResources,
  paletteResourceTarget,
  type PaletteResource,
  type PaletteResourceKind,
} from "@/lib/paletteResources";
import { credentialsApi, dashboardApi, dataTablesApi } from "@/services/api";

export interface UsePaletteResources {
  resources: Ref<Record<PaletteResourceKind, PaletteResource[]>>;
  loadResources: () => Promise<void>;
  openResource: (
    resource: Pick<PaletteResource, "kind" | "id">,
    event?: MouseEvent | KeyboardEvent,
  ) => void;
}

/** Loads the user's data tables, dashboards and credentials for Ctrl+K and opens the picked one. */
export function usePaletteResources(): UsePaletteResources {
  const router = useRouter();
  const resources = ref<Record<PaletteResourceKind, PaletteResource[]>>({
    "data-table": [],
    dashboard: [],
    credential: [],
  });

  // Each list appears when it arrives. One that fails keeps what the palette had before.
  async function fill(
    kind: PaletteResourceKind,
    load: () => Promise<PaletteResource[]>,
  ): Promise<void> {
    try {
      resources.value[kind] = await load();
    } catch {
      // The other groups still work, and the tab itself reports its own errors.
    }
  }

  async function loadResources(): Promise<void> {
    await Promise.all([
      fill("data-table", async () => dataTableResources(await dataTablesApi.list())),
      fill("dashboard", async () => dashboardResources(await dashboardApi.list())),
      fill("credential", async () => credentialResources(await credentialsApi.list())),
    ]);
  }

  function openResource(
    resource: Pick<PaletteResource, "kind" | "id">,
    event?: MouseEvent | KeyboardEvent,
  ): void {
    const target = paletteResourceTarget(resource);
    if (isPaletteOpenInNewTab(event)) {
      window.open(router.resolve(target).href, "_blank", "noopener,noreferrer");
      return;
    }
    void router.push(target);
  }

  return { resources, loadResources, openResource };
}
