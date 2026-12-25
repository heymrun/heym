<script setup lang="ts">
import { computed, onMounted, ref, useId } from "vue";
import { Eye, EyeOff } from "lucide-vue-next";

import type { BrowserVaultEntry, BrowserVaultEntryInput } from "@/types/credential";
import Button from "@/components/ui/Button.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import { baseSite } from "@/lib/browserVault";
import { responseDetail } from "@/lib/responseDetail";

/** One entry of a browser agent's vault. What is typed here is gone once the form is closed. */
const props = defineProps<{
  /** The entry that is changed; without one it is new. */
  entry?: BrowserVaultEntry;
  /** The agent's website, which is where an entry is for unless its owner says otherwise. */
  address: string;
  disabled?: boolean;
  save: (data: BrowserVaultEntryInput) => Promise<void>;
}>();
const emit = defineEmits<{ close: [] }>();

const id = useId();
const key = ref(props.entry?.key ?? "");
const value = ref("");
const description = ref(props.entry?.description ?? "");
const site = ref(props.entry?.site ?? baseSite(props.address));
const shared = ref(props.entry?.shared ?? false);
const shown = ref(false);
const saving = ref(false);
const error = ref("");
const keyInput = ref<{ focus: () => void } | null>(null);
const busy = computed((): boolean => props.disabled || saving.value);

onMounted(() => keyInput.value?.focus());

/** Save the entry and close; false when that failed and the form stays open. */
async function submit(): Promise<boolean> {
  if (busy.value) return false;
  const blank = !value.value.trim();
  error.value = !key.value.trim() ? "Enter a key." : blank && !props.entry ? "Enter a value." : "";
  if (error.value) return false;
  saving.value = true;
  try {
    await props.save({
      key: key.value,
      // A blank value keeps the saved one.
      value: blank ? null : value.value,
      description: description.value,
      site: site.value,
      shared: shared.value,
    });
    emit("close");
    return true;
  } catch (failure) {
    error.value = responseDetail(failure) ?? "This could not be saved. Try again.";
    return false;
  } finally {
    saving.value = false;
  }
}

/** Save it unless nothing was entered yet, for the form around it that is saved and closed. */
async function savePending(): Promise<boolean> {
  return (!props.entry && !key.value.trim() && !value.value.trim()) || submit();
}

defineExpose({ savePending });
</script>

<template>
  <!-- No form element: it stands inside the form of the credential. -->
  <div
    role="group"
    :aria-label="entry ? 'Edit value' : 'New value'"
    class="space-y-3 rounded-md bg-muted/40 p-3"
    data-testid="browser-vault-form"
    @keydown.enter.prevent.stop="submit"
  >
    <div class="space-y-1.5">
      <Label :for="`${id}-key`">Key</Label>
      <Input
        :id="`${id}-key`"
        ref="keyInput"
        v-model="key"
        placeholder="linkedin_password"
        maxlength="100"
        autocomplete="off"
        :disabled="busy"
      />
    </div>
    <div class="space-y-1.5">
      <Label :for="`${id}-value`">Value</Label>
      <div class="relative">
        <Input
          :id="`${id}-value`"
          v-model="value"
          :type="shown ? 'text' : 'password'"
          :placeholder="entry ? '(leave empty to keep it)' : ''"
          maxlength="1000"
          autocomplete="new-password"
          data-1p-ignore
          class="pr-10"
          :disabled="busy"
        />
        <button
          type="button"
          class="absolute right-2 top-1/2 -translate-y-1/2 rounded text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          :aria-label="shown ? 'Hide what you typed' : 'Show what you typed'"
          :aria-pressed="shown"
          @click="shown = !shown"
          @keydown.enter.stop
        >
          <component
            :is="shown ? EyeOff : Eye"
            class="h-4 w-4"
          />
        </button>
      </div>
      <p class="text-xs text-muted-foreground">
        Encrypted, and never shown again after you save it.
      </p>
    </div>
    <div class="space-y-1.5">
      <Label :for="`${id}-description`">Description</Label>
      <Input
        :id="`${id}-description`"
        v-model="description"
        placeholder="Password of my LinkedIn account"
        maxlength="500"
        autocomplete="off"
        :disabled="busy"
      />
      <p class="text-xs text-muted-foreground">
        The AI reads the key and this text to find the right value.
      </p>
    </div>
    <div class="space-y-1.5">
      <Label :for="`${id}-site`">Website</Label>
      <Input
        :id="`${id}-site`"
        v-model="site"
        placeholder="linkedin.com"
        autocomplete="off"
        :disabled="busy"
      />
      <p class="text-xs text-muted-foreground">
        linkedin.com also covers www.linkedin.com and pages such as /login. Enter * for every website.
      </p>
    </div>
    <label class="flex items-center gap-2 text-sm">
      <input
        v-model="shared"
        type="checkbox"
        class="h-4 w-4 rounded border-border"
        :disabled="busy"
      >
      People I share this agent with can use it
    </label>
    <p
      v-if="error"
      role="alert"
      class="text-xs text-destructive"
    >
      {{ error }}
    </p>
    <div class="flex justify-end gap-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="busy"
        @click="emit('close')"
        @keydown.enter.stop
      >
        Cancel
      </Button>
      <Button
        type="button"
        size="sm"
        :loading="saving"
        :disabled="busy"
        @click="submit"
        @keydown.enter.stop
      >
        Save value
      </Button>
    </div>
  </div>
</template>
