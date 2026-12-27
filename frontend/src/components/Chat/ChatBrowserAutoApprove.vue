<script setup lang="ts">
import { computed, ref, watch } from "vue";

/**
 * Whether a browser sends forms and presses buttons without asking its user. It holds for this browser
 * only. Whoever cannot change it sees it only while it is on.
 */
interface Props {
  enabled: boolean;
  change?: (enabled: boolean) => Promise<void>;
}

const props = defineProps<Props>();

/** Where the user put the switch, until the browser says so itself. */
const wanted = ref<boolean | null>(null);
const saving = ref(false);
const failed = ref(false);
const on = computed((): boolean => wanted.value ?? props.enabled);

watch(
  () => props.enabled,
  () => {
    wanted.value = null;
    failed.value = false;
  },
);

async function toggle(): Promise<void> {
  if (saving.value || !props.change) return;
  wanted.value = !on.value;
  saving.value = true;
  failed.value = false;
  try {
    await props.change(wanted.value);
  } catch {
    wanted.value = null;
    failed.value = true;
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <span
    v-if="change || enabled"
    class="flex shrink-0 items-center gap-1.5 text-[11px]"
  >
    <span
      v-if="failed"
      role="alert"
      class="text-destructive"
    >Not changed</span>
    <button
      v-if="change"
      type="button"
      role="switch"
      class="flex h-6 items-center gap-1.5 rounded-md px-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      :aria-checked="on"
      :aria-busy="saving"
      title="Send forms and press buttons without asking you, in this browser only. What waits for you now is approved too."
      data-testid="chat-browser-auto-approve"
      @click="toggle"
    >
      <span>Auto-approve</span>
      <span
        aria-hidden="true"
        class="inline-flex h-4 w-7 shrink-0 items-center rounded-full border transition-colors motion-reduce:transition-none"
        :class="on ? 'border-primary bg-primary dark:border-primary-solid dark:bg-primary-solid' : 'border-muted-foreground/50 bg-muted'"
      >
        <span
          class="h-3 w-3 rounded-full shadow-sm transition-transform motion-reduce:transition-none"
          :class="on ? 'translate-x-[13px] bg-primary-foreground dark:bg-primary-solid-foreground' : 'translate-x-px bg-muted-foreground'"
        />
      </span>
    </button>
    <span v-else>Auto-approve is on</span>
  </span>
</template>
