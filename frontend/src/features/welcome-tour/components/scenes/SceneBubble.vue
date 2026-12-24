<script setup lang="ts">
interface Props {
  x: number;
  y: number;
  width: number;
  lines: string[];
  /** What the person wrote, as opposed to an answer. */
  mine?: boolean;
}

withDefaults(defineProps<Props>(), { mine: false });
</script>

<template>
  <g :class="{ 'is-mine': mine }">
    <rect
      class="scene-surface"
      :x="x"
      :y="y"
      :width="width"
      :height="18 + lines.length * 18"
      rx="14"
    />
    <text
      v-for="(line, index) in lines"
      :key="line"
      :class="{ 'scene-muted': index > 0 && !mine }"
      :x="x + 14"
      :y="y + 22.5 + index * 18"
    >
      {{ line }}
    </text>
  </g>
</template>

<style scoped>
.is-mine .scene-surface {
  fill: hsl(var(--primary));
  stroke: none;
}

.scene .is-mine text {
  fill: hsl(var(--primary-foreground));
}
</style>
