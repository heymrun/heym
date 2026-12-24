<script setup lang="ts">
import { computed, type Component } from "vue";
import { BellRing, Mail, MessageSquare, Workflow } from "lucide-vue-next";

import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const ERRORS = [1, 2, 1, 3, 2, 1, 2, 3, 4, 7, 9];
const LIMIT = 5;
const BASE_Y = 244;
const PER_ERROR = 13;
/** The bars that are there from the start; the others arrive one by one. */
const EARLIER = 8;

const CHANNELS: { y: number; label: string; icon: Component; color: string }[] = [
  { y: 60, label: "Slack", icon: MessageSquare, color: "node-slack" },
  { y: 127, label: "Email", icon: Mail, color: "node-email" },
  { y: 194, label: "Any workflow", icon: Workflow, color: "primary" },
];

const FIRING = 2;
const TELLING = 4;
const TOLD = 5;

const step = useSceneSteps([1000, 900, 700, 700, 800, 3000]);
const isFiring = computed(() => step.value >= FIRING);

function isShown(index: number): boolean {
  return index < EARLIER + step.value;
}
</script>

<template>
  <SceneFrame>
    <SceneEdge
      v-for="channel in CHANNELS"
      :key="channel.label"
      :from="[372, 150]"
      :to="[442, channel.y + 23]"
      :light="step === TELLING ? 'forward' : null"
      on
    />

    <rect
      class="scene-surface"
      x="20"
      y="28"
      width="352"
      height="244"
      rx="16"
    />
    <g
      class="bell"
      :class="{ 'is-ringing': isFiring }"
    >
      <rect
        x="36"
        y="42"
        width="30"
        height="30"
        rx="9"
      />
      <g class="bell__icon">
        <BellRing
          x="43"
          y="49"
          :size="16"
        />
      </g>
    </g>
    <text
      x="78"
      y="61.5"
    >
      Invoice sync errors
    </text>
    <ScenePill
      :key="String(isFiring)"
      class="state"
      :x="isFiring ? 284 : 304"
      :y="45"
      :width="isFiring ? 72 : 52"
      :label="isFiring ? 'Firing' : 'OK'"
      :color="isFiring ? 'destructive' : 'success'"
      dot
    />
    <path
      class="scene-divider"
      d="M20 86 H372"
    />

    <rect
      v-for="(count, index) in ERRORS"
      :key="index"
      class="bar"
      :class="{ 'is-on': isShown(index), 'is-over': count > LIMIT }"
      :x="40 + index * 29"
      :y="BASE_Y - count * PER_ERROR"
      width="20"
      :height="count * PER_ERROR"
      rx="5"
    />
    <path
      class="limit"
      :class="{ 'is-crossed': isFiring }"
      :d="`M36 ${BASE_Y - LIMIT * PER_ERROR} H356`"
    />
    <text
      class="scene-muted"
      x="38"
      :y="BASE_Y - LIMIT * PER_ERROR - 9"
    >
      Your limit: 5 errors in an hour
    </text>

    <SceneNode
      v-for="channel in CHANNELS"
      :key="channel.label"
      :x="442"
      :y="channel.y"
      :width="142"
      :label="channel.label"
      :icon="channel.icon"
      :color="channel.color"
      :active="step === TELLING"
      :done="step >= TOLD"
      plain
    />
  </SceneFrame>
</template>

<style scoped>
.bell {
  color: hsl(var(--muted-foreground));
  transition: color 0.3s ease;
}

.bell rect {
  fill: hsl(var(--muted));
  transition: fill 0.3s ease;
}

.bell.is-ringing {
  color: hsl(var(--destructive));
}

.bell.is-ringing rect {
  fill: hsl(var(--destructive) / 0.14);
}

.bell.is-ringing .bell__icon {
  transform-box: fill-box;
  transform-origin: 50% 10%;
  animation: bell-ring 0.9s ease-in-out;
}

.state {
  animation: state-in 0.3s ease-out;
}

.bar {
  fill: hsl(var(--primary) / 0.45);
  transform: scaleY(0);
  transform-box: fill-box;
  transform-origin: bottom;
}

.bar.is-over {
  fill: hsl(var(--destructive));
}

.bar.is-on {
  transform: none;
  transition: transform 0.5s cubic-bezier(0.34, 1.3, 0.64, 1);
}

.limit {
  stroke: hsl(var(--muted-foreground) / 0.7);
  stroke-width: 1.5;
  stroke-dasharray: 5 4;
  transition: stroke 0.3s ease;
}

.limit.is-crossed {
  stroke: hsl(var(--destructive));
}

@keyframes bell-ring {
  15%,
  55% {
    transform: rotate(14deg);
  }

  35%,
  75% {
    transform: rotate(-14deg);
  }
}

@keyframes state-in {
  from {
    opacity: 0;
  }
}
</style>
