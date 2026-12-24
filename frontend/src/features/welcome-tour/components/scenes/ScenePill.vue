<script setup lang="ts">
import { computed, type Component } from "vue";

interface Props {
  x: number;
  y: number;
  width: number;
  label: string;
  /** A theme color without its dashes, such as `success`. */
  color: string;
  dot?: boolean;
  icon?: Component;
}

const props = withDefaults(defineProps<Props>(), { dot: false, icon: undefined });

const labelIsCentered = computed(() => !props.dot && !props.icon);
</script>

<template>
  <g :style="{ '--tone': `var(--${color})` }">
    <rect
      class="scene-pill__shape"
      :x="x"
      :y="y"
      :width="width"
      height="24"
      rx="12"
    />
    <circle
      v-if="dot"
      class="scene-pill__dot"
      :cx="x + 14"
      :cy="y + 12"
      r="3.5"
    />
    <component
      :is="icon"
      v-if="icon"
      class="scene-pill__icon"
      :x="x + 10"
      :y="y + 6.5"
      :size="11"
      :stroke-width="2.5"
    />
    <text
      class="scene-small"
      :x="labelIsCentered ? x + width / 2 : x + 25"
      :y="y + 16.2"
      :text-anchor="labelIsCentered ? 'middle' : 'start'"
    >
      {{ label }}
    </text>
  </g>
</template>

<style scoped>
.scene-pill__shape {
  fill: color-mix(in srgb, hsl(var(--tone)) 14%, hsl(var(--card)));
  stroke: hsl(var(--tone) / 0.4);
}

.scene-pill__dot {
  fill: hsl(var(--tone));
}

.scene-pill__icon {
  color: hsl(var(--tone));
}
</style>
