import { createRenderer, h, nextTick, ref, ssrContextKey } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import CredentialDialog from "@/components/Credentials/CredentialDialog.vue";
import { credentialsPortKey, type CredentialsPort } from "@/ports";
import type { Credential } from "@/types/credential";

// This project has no jsdom/@vue/test-utils, so mount with a no-op custom
// renderer like useWorkflowRowStatus.test.ts does: no DOM is needed, but
// app.mount() still runs Vue's real component lifecycle, including the watch
// that hydrates the dialog when it opens.
const { createApp } = createRenderer<object, object>({
  createElement: () => ({}),
  insert: () => {},
  remove: () => {},
  setElementText: () => {},
  createText: () => ({}),
  createComment: () => ({}),
  setText: () => {},
  patchProp: () => {},
  parentNode: () => null,
  nextSibling: () => null,
});

function apiError(detail: string): unknown {
  return { isAxiosError: true, response: { status: 400, data: { detail } } };
}

interface DialogSetupState {
  handleSave: () => Promise<void>;
  // setupState is proxyRefs-wrapped, so refs read unwrapped here.
  error: string;
}

interface MountedDialog {
  save: () => Promise<void>;
  shownError: () => string;
  update: ReturnType<typeof vi.fn>;
}

function mountDialog(credential: Credential, updateImpl: () => Promise<never>): MountedDialog {
  const update = vi.fn(updateImpl);
  const port = {
    get: vi.fn(),
    create: vi.fn(),
    update,
    testConnection: vi.fn(),
    getModels: vi.fn(),
    getModelRouterConfig: vi.fn(),
    listLLM: vi.fn(),
    listDecision: vi.fn(),
    googleSheetsOAuthAuthorize: vi.fn(),
    googleDriveOAuthAuthorize: vi.fn(),
    bigQueryOAuthAuthorize: vi.fn(),
    notionOAuthAuthorize: vi.fn(),
    linearOAuthAuthorize: vi.fn(),
    codexOAuthStart: vi.fn(),
    codexOAuthComplete: vi.fn(),
    codexDeviceStart: vi.fn(),
    codexDevicePoll: vi.fn(),
  } as unknown as CredentialsPort;
  const open = ref(false);
  const app = createApp({
    render: () => h(CredentialDialog, { open: open.value, credential }),
  });
  app.provide(credentialsPortKey, port);
  app.provide(ssrContextKey, { modules: new Set() });
  app.mount({});

  // Vitest compiles <script setup> for SSR, so the dialog's bindings are not
  // exposed on its public instance; reach them through the mounted instance's
  // setup state instead.
  const setupState = (
    app as unknown as {
      _instance: { subTree: { component: { setupState: DialogSetupState } } };
    }
  )._instance.subTree.component.setupState;

  return {
    update,
    save: async () => {
      open.value = true;
      await nextTick();
      await setupState.handleSave();
    },
    shownError: () => setupState.error,
  };
}

// The dialog reads window.location.origin during setup; there is no DOM in
// this project's tests, so stub just enough of window for it to mount.
beforeEach(() => {
  vi.stubGlobal("window", {
    location: { origin: "http://localhost:4017" },
    addEventListener: () => {},
    removeEventListener: () => {},
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const openaiCredential: Credential = {
  id: "cred-1",
  name: "My OpenAI",
  type: "openai",
  masked_value: "sk-••••",
  header_key: null,
  public_fields: {},
  created_at: new Date().toISOString(),
};

describe("CredentialDialog save errors", () => {
  it("shows the API detail when saving an edit fails", async () => {
    const dialog = mountDialog(openaiCredential, async () => {
      throw apiError("OpenAI credential requires api_key");
    });

    await dialog.save();

    // The rename sends the blank secret the dialog never prefilled; the
    // server rejects it, and the dialog must show why instead of the
    // generic Axios message.
    expect(dialog.update).toHaveBeenCalledWith("cred-1", { config: { api_key: "" } });
    expect(dialog.shownError()).toBe("OpenAI credential requires api_key");
  });

  it("falls back to the error message when the failure has no API detail", async () => {
    const dialog = mountDialog(openaiCredential, async () => {
      throw new Error("Network Error");
    });

    await dialog.save();

    expect(dialog.shownError()).toBe("Network Error");
  });
});
