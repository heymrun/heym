<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import { Square, Volume2 } from "lucide-vue-next";

import type { CredentialListItem } from "@/types/credential";

import Button from "@/components/ui/Button.vue";
import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";
import { createTextToSpeechPlayer } from "@/composables/textToSpeechPlayer";
import { BUILT_IN_VOICE_IDS, isBuiltInVoiceId } from "@/lib/builtInVoices";
import { credentialsApi, voiceApi, type VoiceInfo } from "@/services/api";
import { useAuthStore } from "@/stores/auth";

type VoiceProvider = "heym" | "elevenlabs";

const SAMPLE_TEXT = "Hello, this is how I sound when I read your messages aloud.";
const SAMPLE_ID = "voice-settings-sample";

const PROVIDER_OPTIONS = [
  { value: "heym", label: "Heym (built-in, offline, free)" },
  { value: "elevenlabs", label: "ElevenLabs" },
];

const emit = defineEmits<{ close: [] }>();

const authStore = useAuthStore();
const router = useRouter();

const savedVoiceId = authStore.user?.tts_voice_id ?? "";
const savedCredentialId = authStore.user?.tts_credential_id ?? "";

// Somebody who has not set up a voice yet starts with the one that needs no account.
const provider = ref<VoiceProvider>(
  savedCredentialId && !isBuiltInVoiceId(savedVoiceId) ? "elevenlabs" : "heym",
);
const builtInVoiceId = ref(
  isBuiltInVoiceId(savedVoiceId) ? savedVoiceId : BUILT_IN_VOICE_IDS[0].value,
);

const credentials = ref<CredentialListItem[]>([]);
const voices = ref<VoiceInfo[]>([]);
const credentialId = ref(savedCredentialId);
const elevenLabsVoiceId = ref(isBuiltInVoiceId(savedVoiceId) ? "" : savedVoiceId);
const loadingVoices = ref(false);
const error = ref<string | null>(null);
const saving = ref(false);

const credentialOptions = computed(() => [
  { value: "", label: "Select a credential" },
  ...credentials.value.map((c) => ({ value: c.id, label: c.name })),
]);
const voiceOptions = computed(() => [
  { value: "", label: "Select a voice" },
  ...voices.value.map((v) => ({ value: v.voice_id, label: v.name })),
]);

const canSave = computed(
  (): boolean => provider.value === "heym" || (!!credentialId.value && !!elevenLabsVoiceId.value),
);

const player = createTextToSpeechPlayer({
  streamUrl: (text) => voiceApi.streamUrl(text, { voiceId: builtInVoiceId.value }),
  synthesize: (text) => voiceApi.tts(text, { voiceId: builtInVoiceId.value }),
});
const sampling = computed((): boolean => player.playingId.value === SAMPLE_ID);

async function toggleSample(): Promise<void> {
  error.value = null;
  try {
    await player.speak(SAMPLE_ID, SAMPLE_TEXT);
  } catch {
    player.stop();
    error.value = "Could not play this voice.";
  }
}

async function loadVoices(): Promise<void> {
  voices.value = [];
  if (!credentialId.value) return;
  loadingVoices.value = true;
  error.value = null;
  try {
    voices.value = await voiceApi.listVoices(credentialId.value);
  } catch {
    error.value = "Could not load voices. Check the credential.";
  } finally {
    loadingVoices.value = false;
  }
}

function selectProvider(value: string | undefined): void {
  if (sampling.value) player.stop();
  error.value = null;
  provider.value = value === "elevenlabs" ? "elevenlabs" : "heym";
}

function selectBuiltInVoice(value: string | undefined): void {
  if (sampling.value) player.stop();
  builtInVoiceId.value = value || BUILT_IN_VOICE_IDS[0].value;
}

function selectCredential(value: string | undefined): void {
  credentialId.value = value ?? "";
  elevenLabsVoiceId.value = "";
  void loadVoices();
}

function goToCredentialsTab(): void {
  emit("close");
  void router.push({ name: "dashboard", query: { tab: "credentials" } });
}

async function handleSave(): Promise<void> {
  saving.value = true;
  try {
    const builtIn = provider.value === "heym";
    await authStore.updateUser({
      tts_credential_id: builtIn ? null : credentialId.value,
      tts_voice_id: builtIn ? builtInVoiceId.value : elevenLabsVoiceId.value,
    });
    emit("close");
  } finally {
    saving.value = false;
  }
}

onMounted(async () => {
  credentials.value = await credentialsApi.listByType("elevenlabs");
  await loadVoices();
});

onUnmounted(() => {
  if (sampling.value) player.stop();
});
</script>

<template>
  <div class="space-y-5">
    <div
      class="space-y-2"
      data-testid="voice-provider-field"
    >
      <Label>Voice provider</Label>
      <p class="text-xs text-muted-foreground">
        Used to read messages aloud and power interactive voice mode in chat.
      </p>
      <Select
        :model-value="provider"
        :options="PROVIDER_OPTIONS"
        @update:model-value="selectProvider"
      />
    </div>

    <div
      v-if="provider === 'heym'"
      class="space-y-2"
      data-testid="voice-built-in-field"
    >
      <Label>Voice</Label>
      <div class="flex items-center gap-2">
        <Select
          class="flex-1"
          :model-value="builtInVoiceId"
          :options="BUILT_IN_VOICE_IDS"
          @update:model-value="selectBuiltInVoice"
        />
        <Button
          variant="outline"
          type="button"
          @click="toggleSample"
        >
          <component
            :is="sampling ? Square : Volume2"
            class="mr-2 size-4"
          />
          {{ sampling ? "Stop" : "Listen" }}
        </Button>
      </div>
      <p class="text-xs text-muted-foreground">
        Runs on this Heym instance: no account, no cost, and nothing leaves it. The language is
        detected from the text, and every voice speaks 31 languages, English, German and Turkish
        among them. Chinese is not one of them. Tell people who hear it that the voice is
        AI-generated.
      </p>
    </div>

    <template v-else>
      <div class="space-y-2">
        <Label>ElevenLabs Credential</Label>
        <Select
          :model-value="credentialId"
          :options="credentialOptions"
          @update:model-value="selectCredential"
        />
        <Button
          variant="outline"
          type="button"
          class="mt-1"
          @click="goToCredentialsTab"
        >
          Add credential
        </Button>
      </div>

      <div class="space-y-2">
        <Label>Voice</Label>
        <Select
          v-model="elevenLabsVoiceId"
          :options="voiceOptions"
          :disabled="!credentialId || loadingVoices"
        />
      </div>
    </template>

    <p
      v-if="error"
      class="text-xs text-destructive"
    >
      {{ error }}
    </p>

    <div class="flex justify-end gap-3 pt-2">
      <Button
        variant="outline"
        type="button"
        @click="emit('close')"
      >
        Cancel
      </Button>
      <Button
        type="button"
        :loading="saving"
        :disabled="!canSave"
        @click="handleSave"
      >
        Save Voice Settings
      </Button>
    </div>
  </div>
</template>
