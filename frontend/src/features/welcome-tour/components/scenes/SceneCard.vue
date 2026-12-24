<script setup lang="ts">
import { computed } from "vue";

interface Props {
  x: number;
  y: number;
  width: number;
  height: number;
  radius?: number;
  /** A theme color without its dashes, such as `node-agent`. */
  color: string;
  /** Draws a ring around the card while it works. */
  active?: boolean;
  /** Something outside the canvas, so without the colored edge of a node. */
  plain?: boolean;
}

const props = withDefaults(defineProps<Props>(), { radius: 16, active: false, plain: false });

const EDGE = 3;
/** The colored edge at the top, cut to the round corners of the card. */
const edge = computed(() => {
  const { x, y, width, radius: r } = props;
  const inset = r - Math.sqrt(r ** 2 - (r - EDGE) ** 2);
  return `M${x + inset} ${y + EDGE} A${r} ${r} 0 0 1 ${x + r} ${y} H${x + width - r} A${r} ${r} 0 0 1 ${x + width - inset} ${y + EDGE} Z`;
});
</script>

<template>
  <g :style="{ '--tone': `var(--${color})` }">
    <rect
      class="scene-card__ring"
      :class="{ 'is-on': active }"
      :x="x - 4"
      :y="y - 4"
      :width="width + 8"
      :height="height + 8"
      :rx="radius + 4"
    />
    <rect
      :class="plain ? 'scene-surface' : 'scene-card__surface'"
      :x="x"
      :y="y"
      :width="width"
      :height="height"
      :rx="radius"
    />
    <path
      v-if="!plain"
      class="scene-card__edge"
      :d="edge"
    />
  </g>
</template>

<style scoped>
.scene-card__surface {
  fill: hsl(var(--card));
  stroke: hsl(var(--tone) / 0.6);
}

.scene-card__edge {
  fill: hsl(var(--tone));
}

.scene-card__ring {
  fill: hsl(var(--tone) / 0.1);
  stroke: hsl(var(--tone) / 0.55);
  stroke-width: 1.5;
  opacity: 0;
  transition: opacity 0.3s ease;
}

.scene-card__ring.is-on {
  opacity: 1;
}
</style>
