<script setup lang="ts">
import { computed, ref, watch } from "vue";

import type { CredentialListItem } from "@/types/credential";

import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";
import Textarea from "@/components/ui/Textarea.vue";
import { responseDetail } from "@/lib/responseDetail";
import { credentialsApi, vectorStoresApi, type VectorStore } from "@/services/api";

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ close: []; created: [store: VectorStore] }>();

const newStoreName = ref("");
const newStoreDescription = ref("");
const newStoreCredentialId = ref("");
const newStoreCollectionName = ref("");
const newStoreDbType = ref<"qdrant" | "pgvector">("qdrant");
const vectorCredentials = ref<CredentialListItem[]>([]);
const loading = ref(false);
const saving = ref(false);
const createError = ref("");

const dbTypeOptions = [
  { value: "qdrant", label: "Qdrant" },
  { value: "pgvector", label: "Postgres (pgvector)" },
];

function credentialBackend(credential: CredentialListItem): string {
  // Legacy credentials imply their backend by type; a RAG credential names it.
  if (credential.type === "rag") {
    return credential.public_fields?.db_type === "pgvector" ? "pgvector" : "qdrant";
  }
  return credential.type;
}

const filteredCredentials = computed(() =>
  vectorCredentials.value.filter((credential) => credentialBackend(credential) === newStoreDbType.value),
);
const credentialOptions = computed(() => [
  { value: "", label: loading.value ? "Loading credentials…" : "Select a credential" },
  ...filteredCredentials.value.map((credential) => ({
    value: credential.id,
    label: credential.type === "rag" ? `${credential.name} (custom embeddings)` : credential.name,
  })),
]);

watch(
  () => props.open,
  async (open, _previous, onCleanup): Promise<void> => {
    if (!open) return;
    let active = true;
    onCleanup(() => { active = false; });
    newStoreName.value = "";
    newStoreDescription.value = "";
    newStoreCredentialId.value = "";
    newStoreCollectionName.value = "";
    newStoreDbType.value = "qdrant";
    createError.value = "";
    vectorCredentials.value = [];
    loading.value = true;
    const [qdrant, pgvector, rag] = await Promise.all([
      credentialsApi.listByType("qdrant").catch(() => []),
      credentialsApi.listByType("pgvector").catch(() => []),
      credentialsApi.listByType("rag").catch(() => []),
    ]);
    if (!active) return;
    vectorCredentials.value = [...qdrant, ...pgvector, ...rag];
    loading.value = false;
  },
  { immediate: true },
);

function onDbTypeChange(value: string | undefined): void {
  newStoreDbType.value = value === "pgvector" ? "pgvector" : "qdrant";
  newStoreCredentialId.value = "";
}

function close(): void {
  if (!saving.value) emit("close");
}

async function createVectorStore(): Promise<void> {
  if (saving.value || !newStoreName.value.trim() || !newStoreCredentialId.value) return;

  saving.value = true;
  createError.value = "";
  try {
    const store = await vectorStoresApi.create({
      name: newStoreName.value.trim(),
      description: newStoreDescription.value.trim() || undefined,
      credential_id: newStoreCredentialId.value,
      collection_name: newStoreCollectionName.value.trim() || undefined,
    });
    emit("created", store);
  } catch (error: unknown) {
    createError.value = responseDetail(error) ?? "Failed to create vector store";
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Dialog
    :open="open"
    title="New Vector Store"
    :close-on-escape="!saving"
    @close="close"
  >
    <form
      class="space-y-4"
      @submit.prevent="createVectorStore"
    >
      <div class="space-y-2">
        <Label for="store-name">Name <span class="text-destructive">*</span></Label>
        <Input
          id="store-name"
          v-model="newStoreName"
          placeholder="My Vector Store"
          :disabled="saving"
        />
      </div>

      <div class="space-y-2">
        <Label for="store-description">Description</Label>
        <Textarea
          id="store-description"
          v-model="newStoreDescription"
          placeholder="Optional description"
          :rows="2"
          :disabled="saving"
        />
      </div>

      <div class="space-y-2">
        <Label class="block space-y-2">
          <span>Database <span class="text-destructive">*</span></span>
          <Select
            :model-value="newStoreDbType"
            :options="dbTypeOptions"
            :disabled="saving"
            @update:model-value="onDbTypeChange"
          />
        </Label>
        <p class="text-xs text-muted-foreground">
          Qdrant uses an external server; Postgres (pgvector) stores vectors in Heym's own database.
        </p>
      </div>

      <div class="space-y-2">
        <Label class="block space-y-2">
          <span>Credential <span class="text-destructive">*</span></span>
          <Select
            v-model="newStoreCredentialId"
            :options="credentialOptions"
            :disabled="loading || saving"
          />
        </Label>
        <p
          v-if="!loading && filteredCredentials.length === 0"
          class="text-xs text-amber-500"
        >
          No {{ newStoreDbType === "pgvector" ? "Postgres (pgvector)" : "Qdrant" }} credentials found.
          <a
            href="/?tab=credentials"
            class="text-primary hover:underline"
            @click.prevent="$router.push('/?tab=credentials')"
          >Create one</a> first.
        </p>
      </div>

      <div class="space-y-2">
        <Label for="store-collection">Collection Name (optional)</Label>
        <Input
          id="store-collection"
          v-model="newStoreCollectionName"
          placeholder="heym_vs_auto_generated"
          :disabled="saving"
        />
        <p class="text-xs text-muted-foreground">
          Leave empty for auto-generated name
        </p>
      </div>

      <p
        v-if="createError"
        role="alert"
        class="text-sm text-destructive"
      >
        {{ createError }}
      </p>

      <div class="flex justify-end gap-3 pt-4">
        <Button
          variant="outline"
          type="button"
          :disabled="saving"
          @click="close"
        >
          Cancel
        </Button>
        <Button
          type="submit"
          :loading="saving"
          :disabled="!newStoreName.trim() || !newStoreCredentialId"
        >
          Create
        </Button>
      </div>
    </form>
  </Dialog>
</template>
