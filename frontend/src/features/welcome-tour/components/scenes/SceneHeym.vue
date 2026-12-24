<script setup lang="ts">
import { useId } from "vue";

interface Props {
  cx: number;
  cy: number;
  working: boolean;
}

defineProps<Props>();

const gradientId = useId();
</script>

<template>
  <g
    class="heym"
    :class="{ 'is-working': working }"
  >
    <defs>
      <linearGradient
        :id="gradientId"
        x1="0"
        y1="0"
        x2="1"
        y2="1"
      >
        <stop stop-color="#8B5CF6" />
        <stop
          offset="1"
          stop-color="#6366F1"
        />
      </linearGradient>
    </defs>
    <rect
      class="heym__halo"
      :x="cx - 54"
      :y="cy - 54"
      width="108"
      height="108"
      rx="32"
    />
    <rect
      :x="cx - 42"
      :y="cy - 42"
      width="84"
      height="84"
      rx="22"
      :fill="`url(#${gradientId})`"
    />
    <path
      :d="`M${cx - 21} ${cy}h15.75M${cx + 5.25} ${cy}H${cx + 21}M${cx - 5.25} ${cy - 15.75}v31.5M${cx + 5.25} ${cy - 15.75}v31.5`"
      stroke="#fff"
      stroke-width="5.25"
      stroke-linecap="round"
    />
  </g>
</template>

<style scoped>
.heym {
  transform-box: fill-box;
  transform-origin: center;
  transition: transform 0.35s cubic-bezier(0.34, 1.6, 0.64, 1);
}

.heym.is-working {
  transform: scale(1.07);
}

.heym__halo {
  fill: hsl(var(--primary) / 0.12);
  stroke: hsl(var(--primary) / 0.25);
  transform-box: fill-box;
  transform-origin: center;
  transition: transform 0.45s ease-out, fill 0.3s ease;
}

.heym.is-working .heym__halo {
  fill: hsl(var(--primary) / 0.22);
  transform: scale(1.1);
}
</style>
