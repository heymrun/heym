<script setup lang="ts">
interface Props {
  x: number;
  y: number;
  width: number;
  name: string;
  type: string;
  /** A theme color without its dashes, such as `node-gmail`. */
  color: string;
  note?: string;
}

withDefaults(defineProps<Props>(), { note: undefined });
</script>

<template>
  <g :style="{ '--tone': `var(--${color})` }">
    <rect
      class="scene-surface"
      :x="x"
      :y="y"
      :width="width"
      height="48"
      rx="11"
    />
    <rect
      class="scene-file__type"
      :x="x + 10"
      :y="y + 13"
      width="36"
      height="22"
      rx="6"
    />
    <text
      class="scene-file__type-name"
      :x="x + 28"
      :y="y + 27.6"
      text-anchor="middle"
    >
      {{ type }}
    </text>
    <text
      :x="x + 56"
      :y="note ? y + 21 : y + 28.5"
    >
      {{ name }}
    </text>
    <text
      v-if="note"
      class="scene-muted"
      :x="x + 56"
      :y="y + 37"
    >
      {{ note }}
    </text>
  </g>
</template>

<style scoped>
.scene-file__type {
  fill: hsl(var(--tone));
}

.scene text.scene-file__type-name {
  fill: #fff;
  font-size: 10px;
  font-weight: 700;
}
</style>
