<script setup lang="ts">
import { defineAsyncComponent } from "vue";

interface Props {
  open: boolean;
}

defineProps<Props>();

const emit = defineEmits<{
  (e: "close"): void;
  (e: "create"): void;
  (e: "browse-templates"): void;
}>();

// Loaded on demand: once somebody has a workflow, they never need it.
const WelcomeTourDialog = defineAsyncComponent(
  () => import("@/features/welcome-tour/components/WelcomeTourDialog.vue"),
);
</script>

<template>
  <Teleport to="body">
    <Transition
      name="welcome-tour"
      :duration="{ enter: 350, leave: 200 }"
    >
      <WelcomeTourDialog
        v-if="open"
        @close="emit('close')"
        @create="emit('create')"
        @browse-templates="emit('browse-templates')"
      />
    </Transition>
  </Teleport>
</template>
