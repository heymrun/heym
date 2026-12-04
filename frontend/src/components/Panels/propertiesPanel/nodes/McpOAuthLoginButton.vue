<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { KeyRound, Loader2 } from "lucide-vue-next";
import Button from "@/components/ui/Button.vue";
import { mcpApi } from "@/services/api";

const props = defineProps<{
  url: string;
  agentLabel: string | null;
  mcpLabel: string;
  credentialId: string;
  active: boolean;
}>();

const emit = defineEmits<{
  prepared: [credentialId: string];
  signedIn: [credentialId: string];
}>();

const busy = ref(false);
const connected = ref(props.active);
const error = ref("");
let popup: Window | null = null;
let poll = 0;

const concrete = computed((): boolean => {
  const url = props.url.trim();
  if (!url || url.includes("$")) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
});

const label = computed((): string => {
  if (busy.value) return "Signing in…";
  if (connected.value) return "Signed in";
  return "OAuth Login";
});

function mcpName(): string {
  const name = props.mcpLabel.trim();
  if (name) return name;
  try {
    return new URL(props.url).hostname;
  } catch {
    return "";
  }
}

function errorDetail(err: unknown): string {
  if (err && typeof err === "object" && "response" in err) {
    const detail = (err as { response?: { data?: { detail?: string } } }).response?.data?.detail;
    if (typeof detail === "string" && detail) return detail;
  }
  return "OAuth login failed.";
}

function stop(): void {
  busy.value = false;
  window.clearInterval(poll);
  window.removeEventListener("message", onMessage);
  popup = null;
}

async function refreshStatus(): Promise<void> {
  if (!props.credentialId || !concrete.value) {
    connected.value = false;
    return;
  }
  try {
    const status = await mcpApi.oauthStatus(props.credentialId, props.url.trim());
    connected.value = status.connected;
    if (status.connected && !props.active) emit("signedIn", props.credentialId);
  } catch {
    connected.value = false;
  }
}

function onMessage(event: MessageEvent): void {
  if (event.origin !== window.location.origin) return;
  if (popup && event.source !== popup) return;
  const data = event.data as { type?: string; message?: string; credentialId?: string };
  if (!data || typeof data.type !== "string") return;
  if (data.type === "mcp-oauth-success" && data.credentialId) {
    connected.value = true;
    error.value = "";
    emit("signedIn", data.credentialId);
    stop();
    return;
  }
  if (data.type === "mcp-oauth-error") {
    error.value = data.message || "OAuth login failed.";
    connected.value = false;
    stop();
  }
}

async function login(): Promise<void> {
  if (!concrete.value || busy.value) return;
  error.value = "";
  const opened = window.open("about:blank", "heym-mcp-oauth", "width=520,height=720");
  if (!opened) {
    error.value = "The browser blocked the login window.";
    return;
  }
  popup = opened;
  busy.value = true;
  window.addEventListener("message", onMessage);
  try {
    const started = await mcpApi.oauthStart({
      url: props.url.trim(),
      is_agent: props.agentLabel !== null,
      agent_label: props.agentLabel ?? "",
      mcp_name: mcpName(),
      credential_id: props.credentialId || undefined,
    });
    emit("prepared", started.credential_id);
    opened.location.href = started.authorization_url;
    poll = window.setInterval(() => {
      if (opened.closed) {
        void refreshStatus().finally(stop);
      }
    }, 1500);
  } catch (err: unknown) {
    opened.close();
    error.value = errorDetail(err);
    stop();
  }
}

onMounted(() => {
  void refreshStatus();
});

onUnmounted(stop);
</script>

<template>
  <div class="flex shrink-0 items-center gap-2">
    <Button
      type="button"
      :variant="connected ? 'secondary' : 'outline'"
      size="sm"
      class="shrink-0 gap-1"
      :disabled="!concrete || busy"
      :title="concrete ? 'Sign in to this MCP server' : 'OAuth Login needs a concrete http(s) URL'"
      @click="login"
    >
      <Loader2
        v-if="busy"
        class="w-3.5 h-3.5 animate-spin"
      />
      <KeyRound
        v-else
        class="w-3.5 h-3.5"
      />
      {{ label }}
    </Button>
    <span
      v-if="error"
      class="max-w-40 truncate text-xs text-destructive"
      :title="error"
    >{{ error }}</span>
  </div>
</template>
