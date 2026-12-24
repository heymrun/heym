<script setup lang="ts">
import type { Component } from "vue";

import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";

interface Props {
  x: number;
  y: number;
  width?: number;
  label: string;
  /** A second, quieter line. */
  note?: string;
  icon: Component;
  /** A theme color without its dashes, such as `node-agent`. */
  color: string;
  active?: boolean;
  done?: boolean;
  /** Something outside the canvas, so without the colored edge of a node. */
  plain?: boolean;
}

withDefaults(defineProps<Props>(), {
  width: 136,
  note: undefined,
  active: false,
  done: false,
  plain: false,
});
</script>

<template>
  <!-- A small copy of the canvas node. Positions are absolute, so the root is free to animate. -->
  <g :style="{ '--tone': `var(--${color})` }">
    <SceneCard
      :x="x"
      :y="y"
      :width="width"
      :height="46"
      :radius="11"
      :color="color"
      :active="active"
      :plain="plain"
    />
    <rect
      class="scene-node__tile"
      :x="x + 10"
      :y="y + 11"
      width="26"
      height="26"
      rx="7"
    />
    <component
      :is="icon"
      class="scene-node__icon"
      :x="x + 16"
      :y="y + 17"
      :size="14"
    />
    <text
      :x="x + 44"
      :y="note ? y + 21 : y + 28.5"
    >
      {{ label }}
    </text>
    <text
      v-if="note"
      class="scene-muted"
      :x="x + 44"
      :y="y + 36.5"
    >
      {{ note }}
    </text>
    <SceneCheck
      class="scene-pop"
      :class="{ 'is-on': done }"
      :cx="x + width - 2"
      :cy="y + 2"
    />
  </g>
</template>

<style scoped>
.scene-node__tile {
  fill: hsl(var(--tone) / 0.12);
}

.scene-node__icon {
  color: hsl(var(--tone));
}
</style>
