<script setup lang="ts">
import { Check, X } from "lucide-vue-next";

interface Props {
  cx: number;
  cy: number;
  /** A tint instead of a solid circle, for lists. */
  soft?: boolean;
  /** A cross instead of the tick. */
  failed?: boolean;
}

withDefaults(defineProps<Props>(), { soft: false, failed: false });
</script>

<template>
  <g
    class="scene-check"
    :class="{ 'scene-check--soft': soft }"
    :style="{ '--tone': `var(--${failed ? 'destructive' : 'success'})` }"
  >
    <circle
      :cx="cx"
      :cy="cy"
      r="8"
    />
    <component
      :is="failed ? X : Check"
      :x="cx - 5"
      :y="cy - 5"
      :size="10"
      :stroke-width="4"
    />
  </g>
</template>

<style scoped>
.scene-check {
  color: #fff;
}

.scene-check circle {
  fill: hsl(var(--tone));
  stroke: hsl(var(--card));
  stroke-width: 2;
}

.scene-check--soft {
  color: hsl(var(--tone));
}

.scene-check--soft circle {
  fill: hsl(var(--tone) / 0.15);
  stroke: none;
}
</style>
