<script setup lang="ts">
import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";

interface Props {
  x: number;
  y: number;
  label: string;
  done: boolean;
}

defineProps<Props>();
</script>

<template>
  <!-- One line of what an agent is doing: it turns while it works, then gets its tick. -->
  <g>
    <SceneCheck
      v-if="done"
      :cx="x + 8"
      :cy="y"
      soft
    />
    <circle
      v-else
      class="scene-step__spinner"
      :cx="x + 8"
      :cy="y"
      r="6"
      pathLength="100"
    />
    <text
      :x="x + 24"
      :y="y + 4.5"
    >
      {{ label }}
    </text>
  </g>
</template>

<style scoped>
.scene-step__spinner {
  fill: none;
  stroke: hsl(var(--primary));
  stroke-width: 2;
  stroke-linecap: round;
  stroke-dasharray: 65 100;
  transform-box: fill-box;
  transform-origin: center;
  animation: scene-step-turn 0.9s linear infinite;
}

@keyframes scene-step-turn {
  to {
    transform: rotate(360deg);
  }
}
</style>
