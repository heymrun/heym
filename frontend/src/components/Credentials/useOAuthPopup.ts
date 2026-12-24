import { onBeforeUnmount, ref, type Ref } from "vue";

import type { Credential } from "@/types/credential";

import { credentialsPortKey, usePort } from "@/ports";

const STATUS_POLL_MS = 2000;
const STATUS_POLL_LIMIT_MS = 10 * 60 * 1000;
const POPUP_CLOSED_POLL_MS = 500;

export interface OAuthPopupState {
  connecting: Ref<boolean>;
  connected: Ref<boolean>;
  connectedCredential: Ref<Credential | null>;
  error: Ref<string>;
}

export interface OAuthPopupConfig {
  windowName: string;
  features: string;
  successType: string;
  errorType: string;
  failureMessage: string;
  onConnected?: (credential: Credential) => void;
}

export interface OAuthPopup {
  /** The authorization page, shown as a link while the flow is open. */
  authUrl: Ref<string>;
  /** The credential this dialog session created, reused by a retry. */
  sessionCredentialId: Ref<string | null>;
  start: (
    prepare: () => Promise<string>,
    authorize: (credentialId: string) => Promise<{ auth_url: string }>,
  ) => Promise<void>;
  openAuthPage: () => void;
  reset: () => void;
}

export function isConnectedMaskedValue(maskedValue: string | null | undefined): boolean {
  return maskedValue === "connected" || !!maskedValue?.startsWith("connected (");
}

/** Whether the callback page opens on another origin, whose message never reaches this one. */
export function returnsElsewhere(authUrl: string, origin: string): boolean {
  try {
    const redirect = new URL(authUrl).searchParams.get("redirect_uri");
    return !!redirect && new URL(redirect).origin !== origin;
  } catch {
    return false;
  }
}

/** Whether the credential holds a working sign-in that it did not have in `before`. */
export function signedInSince(before: Credential | null, now: Credential): boolean {
  if (!isConnectedMaskedValue(now.masked_value) || now.sign_in_ended) return false;
  return !before || before.updated_at !== now.updated_at;
}

/**
 * One OAuth popup flow. The callback page posts to `window.opener`; when the page was
 * opened without one (blocked popup, copied link) or on Heym's origin while Heym Work shows
 * this dialog, the credential is polled instead.
 */
export function useOAuthPopup(state: OAuthPopupState, config: OAuthPopupConfig): OAuthPopup {
  const credentialsApi = usePort(credentialsPortKey);
  const authUrl = ref("");
  const sessionCredentialId = ref<string | null>(null);
  let popup: Window | null = null;
  let credentialId = "";
  let finished = false;
  let checking = false;
  let connectedBefore: Credential | null = null;
  let statusDeadline = 0;
  let closedTimer: ReturnType<typeof setInterval> | null = null;
  let statusTimer: ReturnType<typeof setInterval> | null = null;

  function stopTimers(): void {
    if (closedTimer) clearInterval(closedTimer);
    if (statusTimer) clearInterval(statusTimer);
    closedTimer = null;
    statusTimer = null;
    window.removeEventListener("message", onMessage);
  }

  async function finishConnected(credential: Credential | null): Promise<void> {
    if (finished) return;
    finished = true;
    stopTimers();
    popup?.close();
    popup = null;
    authUrl.value = "";
    let connectedCredential = credential;
    if (!connectedCredential) {
      try {
        connectedCredential = await credentialsApi.get(credentialId);
      } catch {
        connectedCredential = null;
      }
    }
    state.connectedCredential.value = connectedCredential;
    state.connected.value = true;
    state.connecting.value = false;
    if (connectedCredential) config.onConnected?.(connectedCredential);
  }

  function finishFailed(message: string): void {
    if (finished) return;
    finished = true;
    stopTimers();
    state.connecting.value = false;
    state.error.value = message || config.failureMessage;
  }

  function onMessage(event: MessageEvent): void {
    if (event.origin !== window.location.origin || !popup || event.source !== popup) return;
    if (event.data?.type === config.successType && event.data.credentialId === credentialId) {
      void finishConnected(null);
    } else if (event.data?.type === config.errorType) {
      finishFailed(typeof event.data.message === "string" ? event.data.message : "");
    }
  }

  async function checkStatus(): Promise<void> {
    if (finished || checking) return;
    if (Date.now() > statusDeadline) {
      if (statusTimer) clearInterval(statusTimer);
      statusTimer = null;
      return;
    }
    checking = true;
    try {
      const credential = await credentialsApi.get(credentialId);
      if (signedInSince(connectedBefore, credential)) await finishConnected(credential);
    } catch {
      // A failed check is retried on the next tick.
    } finally {
      checking = false;
    }
  }

  function watchPopup(): void {
    if (closedTimer) clearInterval(closedTimer);
    closedTimer = setInterval(() => {
      if (popup && !popup.closed) return;
      if (closedTimer) clearInterval(closedTimer);
      closedTimer = null;
      // Keep `popup` for the source check: its success message can land after it closes.
      state.connecting.value = false;
    }, POPUP_CLOSED_POLL_MS);
  }

  function openAuthPage(): void {
    if (!authUrl.value || finished) return;
    popup = window.open(authUrl.value, config.windowName, config.features);
    if (!popup) return;
    state.connecting.value = true;
    watchPopup();
  }

  async function start(
    prepare: () => Promise<string>,
    authorize: (credentialId: string) => Promise<{ auth_url: string }>,
  ): Promise<void> {
    stopTimers();
    finished = false;
    state.connecting.value = true;
    state.error.value = "";
    const alreadyConnected = state.connected.value;
    try {
      credentialId = await prepare();
      const { auth_url: url } = await authorize(credentialId);
      const elsewhere = returnsElsewhere(url, window.location.origin);
      // A reconnect starts from "connected", so it is polled for only where no message comes.
      connectedBefore = alreadyConnected && elsewhere ? await credentialsApi.get(credentialId) : null;
      authUrl.value = url;
      window.addEventListener("message", onMessage);
      if (!alreadyConnected || elsewhere) {
        statusDeadline = Date.now() + STATUS_POLL_LIMIT_MS;
        statusTimer = setInterval(() => void checkStatus(), STATUS_POLL_MS);
      }
      state.connecting.value = false;
      openAuthPage();
    } catch (err) {
      finishFailed(err instanceof Error ? err.message : "");
    }
  }

  function reset(): void {
    stopTimers();
    popup = null;
    credentialId = "";
    finished = false;
    authUrl.value = "";
    sessionCredentialId.value = null;
  }

  onBeforeUnmount(stopTimers);

  return { authUrl, sessionCredentialId, start, openAuthPage, reset };
}
