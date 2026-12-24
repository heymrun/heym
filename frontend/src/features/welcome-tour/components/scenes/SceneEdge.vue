<script setup lang="ts">
import { computed } from "vue";

import { edgePath, type Light, type Point } from "@/features/welcome-tour/scenePaths";

interface Props {
  from: Point;
  to: Point;
  on: boolean;
  vertical?: boolean;
  light?: Light;
}

const props = withDefaults(defineProps<Props>(), { vertical: false, light: null });

const path = computed(() => edgePath(props.from, props.to, props.vertical));
</script>

<template>
  <g>
    <path
      class="scene-edge"
      :class="{ 'is-on': on }"
      :d="path"
      pathLength="100"
    />
    <g
      v-if="light"
      :key="light"
      class="scene-light"
      :class="{ 'scene-light--back': light === 'back' }"
    >
      <path
        class="scene-light__glow"
        :d="path"
        pathLength="100"
      />
      <path
        :d="path"
        pathLength="100"
      />
    </g>
  </g>
</template>

<style scoped>
/* pathLength is 100, so a connection draws itself over 100 units, however long it is. */
.scene-edge {
  fill: none;
  stroke: hsl(var(--muted-foreground) / 0.45);
  stroke-width: 2;
  stroke-dasharray: 100 200;
  stroke-dashoffset: 101;
  opacity: 0;
  transition: opacity 0.2s ease, stroke-dashoffset 0s 0.2s;
}

.scene-edge.is-on {
  stroke-dashoffset: 0;
  opacity: 1;
  transition: opacity 0.1s ease var(--delay, 0s), stroke-dashoffset 0.5s ease-out var(--delay, 0s);
}

.scene-light path {
  fill: none;
  stroke: hsl(var(--primary));
  stroke-width: 3.5;
  stroke-linecap: round;
  stroke-dasharray: 10 300;
  animation: scene-light 0.7s cubic-bezier(0.45, 0, 0.4, 1) both;
}

.scene-light .scene-light__glow {
  stroke: hsl(var(--primary) / 0.25);
  stroke-width: 10;
}

.scene-light--back path {
  animation-direction: reverse;
}

@media (prefers-reduced-motion: reduce) {
  .scene-light {
    display: none;
  }
}

@keyframes scene-light {
  0% {
    stroke-dashoffset: 10;
    opacity: 0;
  }

  15%,
  85% {
    opacity: 1;
  }

  100% {
    stroke-dashoffset: -100;
    opacity: 0;
  }
}
</style>
