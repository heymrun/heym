<script setup lang="ts">
import { ref, useId, watch } from "vue";
import { Pencil, Plus, Trash2 } from "lucide-vue-next";

import type { BrowserVaultPort } from "@/ports";
import type { BrowserVaultEntry, BrowserVaultEntryInput } from "@/types/credential";
import BrowserVaultForm from "@/components/Credentials/BrowserVaultForm.vue";
import Button from "@/components/ui/Button.vue";
import { responseDetail } from "@/lib/responseDetail";

/**
 * What a browser agent fills in by itself: its owner adds, changes and deletes entries here. Each is
 * saved at once, apart from the form around it. A value goes to Heym once and is never shown again.
 */
const props = defineProps<{
  api: BrowserVaultPort;
  /** The saved agent; a new one has no vault yet. */
  credentialId?: string | null;
  address: string;
  disabled?: boolean;
}>();

const titleId = useId();
const entries = ref<BrowserVaultEntry[]>([]);
const loading = ref(false);
const deleting = ref(false);
const error = ref("");
/** What the open form is for: a new entry or a saved one. */
const editing = ref<"new" | BrowserVaultEntry | null>(null);
/** The entry the host's dialog asks about. */
const removing = ref<BrowserVaultEntry | null>(null);
const form = ref<{ savePending: () => Promise<boolean> } | null>(null);

watch(
  () => props.credentialId,
  async (credentialId): Promise<void> => {
    entries.value = [];
    editing.value = null;
    removing.value = null;
    error.value = "";
    if (!credentialId) return;
    loading.value = true;
    try {
      const found = await props.api.list(credentialId);
      if (props.credentialId === credentialId) entries.value = found;
    } catch (failure) {
      if (props.credentialId === credentialId) error.value = responseDetail(failure) ?? "The vault could not be loaded.";
    } finally {
      if (props.credentialId === credentialId) loading.value = false;
    }
  },
  { immediate: true },
);

function open(entry: "new" | BrowserVaultEntry): void {
  error.value = "";
  editing.value = entry;
}

async function save(data: BrowserVaultEntryInput): Promise<void> {
  const [credentialId, entry] = [props.credentialId, editing.value];
  if (!credentialId || !entry) return;
  const saved = entry === "new"
    ? await props.api.create(credentialId, data)
    : await props.api.update(credentialId, entry.id, data);
  entries.value = [...entries.value.filter((item) => item.id !== saved.id), saved].sort((a, b) => a.key.localeCompare(b.key));
}

function askToRemove(entry: BrowserVaultEntry): void {
  error.value = "";
  if (props.api.deleteDialog) removing.value = entry;
  else if (confirm(`Delete "${entry.key}" from the vault? Its value cannot be restored.`)) void remove(entry);
}

function keep(): void {
  removing.value = null;
  error.value = "";
}

async function remove(entry: BrowserVaultEntry): Promise<void> {
  if (!props.credentialId) return;
  deleting.value = true;
  error.value = "";
  try {
    await props.api.delete(props.credentialId, entry.id);
    entries.value = entries.value.filter((item) => item.id !== entry.id);
    removing.value = null;
  } catch (failure) {
    error.value = responseDetail(failure) ?? "This could not be deleted. Try again.";
  } finally {
    deleting.value = false;
  }
}

defineExpose({
  /** Save what stands in the open form; false when that failed. */
  savePending: async (): Promise<boolean> => form.value?.savePending() ?? true,
});
</script>

<template>
  <section
    class="space-y-3 rounded-md border border-border p-3"
    :aria-labelledby="titleId"
    data-testid="browser-vault"
  >
    <div class="flex items-start justify-between gap-3">
      <div>
        <h3
          :id="titleId"
          class="text-sm font-medium"
        >
          Vault
        </h3>
        <p class="mt-0.5 text-xs text-muted-foreground">
          {{ credentialId
            ? "Values the agent fills in by itself, such as a password. It asks you when nothing here fits."
            : "Create the browser agent first. Then open it again to save values it fills in by itself, such as a password." }}
        </p>
      </div>
      <Button
        v-if="credentialId && !editing"
        type="button"
        variant="outline"
        size="sm"
        class="shrink-0"
        :disabled="disabled || loading"
        @click="open('new')"
      >
        <Plus class="h-3.5 w-3.5" />
        Add value
      </Button>
    </div>

    <ul
      v-if="entries.length > 0 && !editing"
      class="max-h-60 divide-y divide-border overflow-y-auto rounded-md border border-border"
    >
      <li
        v-for="entry in entries"
        :key="entry.id"
        class="flex items-center gap-1 py-2 pl-3 pr-2"
      >
        <div class="min-w-0 flex-1">
          <p class="break-words text-sm font-medium">
            {{ entry.key }}
          </p>
          <p
            v-if="entry.description"
            class="break-words text-xs text-muted-foreground"
          >
            {{ entry.description }}
          </p>
          <p class="break-words text-xs text-muted-foreground">
            {{ entry.site === "*" ? "Every website" : entry.site }}{{ entry.shared ? " · Shared" : "" }}
          </p>
          <p
            v-if="entry.unreadable"
            class="text-xs text-destructive"
          >
            Saved with an encryption key Heym no longer has. Enter the value again.
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          class="h-8 w-8 shrink-0 text-muted-foreground"
          :aria-label="`Edit ${entry.key}`"
          :disabled="disabled || deleting"
          @click="open(entry)"
        >
          <Pencil class="h-3.5 w-3.5" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          class="h-8 w-8 shrink-0 text-muted-foreground hover:text-destructive"
          :aria-label="`Delete ${entry.key}`"
          :disabled="disabled || deleting"
          @click="askToRemove(entry)"
        >
          <Trash2 class="h-3.5 w-3.5" />
        </Button>
      </li>
    </ul>

    <BrowserVaultForm
      v-if="editing"
      ref="form"
      :entry="editing === 'new' ? undefined : editing"
      :address="address"
      :disabled="disabled"
      :save="save"
      @close="editing = null"
    />

    <component
      :is="api.deleteDialog"
      v-if="api.deleteDialog"
      :open="removing !== null"
      :name="removing?.key ?? ''"
      :busy="deleting"
      :error="error"
      @confirm="removing && remove(removing)"
      @cancel="keep"
    />

    <p
      v-if="error && !removing"
      role="alert"
      class="text-xs text-destructive"
    >
      {{ error }}
    </p>
  </section>
</template>
