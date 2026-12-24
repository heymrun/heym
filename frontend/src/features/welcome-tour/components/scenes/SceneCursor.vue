<script setup lang="ts">
interface Props {
  x: number;
  y: number;
  visible: boolean;
  pressed?: boolean;
}

withDefaults(defineProps<Props>(), { pressed: false });
</script>

<template>
  <g
    class="scene-cursor"
    :class="{ 'is-on': visible }"
    :transform="`translate(${x} ${y})`"
  >
    <circle
      v-if="pressed"
      class="scene-cursor__press"
      r="13"
    />
    <path d="M0 0 L16.5 8.2 L9.4 10 L5.3 17.7 Z" />
  </g>
</template>

<style scoped>
.scene-cursor {
  opacity: 0;
  transition: opacity 0.3s ease;
}

.scene-cursor.is-on {
  opacity: 1;
}

.scene-cursor path {
  fill: #fff;
  stroke: #111827;
  stroke-width: 1.3;
  stroke-linejoin: round;
}

.scene-cursor__press {
  fill: hsl(var(--primary) / 0.35);
  transform-box: fill-box;
  transform-origin: center;
  animation: scene-cursor-press 0.45s ease-out both;
}

@keyframes scene-cursor-press {
  from {
    opacity: 1;
    transform: scale(0.2);
  }

  to {
    opacity: 0;
    transform: scale(1.5);
  }
}
</style>
