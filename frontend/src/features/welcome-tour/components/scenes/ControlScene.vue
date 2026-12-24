<script setup lang="ts">
import { computed, type Component } from "vue";
import { Bot, Mails, SendHorizontal, UserCheck } from "lucide-vue-next";

import SceneCursor from "@/features/welcome-tour/components/scenes/SceneCursor.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import { useSceneCursor } from "@/features/welcome-tour/useSceneCursor";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface Row {
  label: string;
  icon: Component;
  color: string;
  /** The step at which this row starts. */
  at: number;
  bar: { x: number; width: number; seconds: number };
  time: string;
}

const WAITING = 3;
const PRESSED = 4;
const APPROVED = 5;
const COMPLETED = 6;

const ROWS: Row[] = [
  { label: "New email", icon: Mails, color: "node-gmail", at: 1, bar: { x: 236, width: 22, seconds: 0.35 }, time: "0.2 s" },
  { label: "Agent", icon: Bot, color: "node-agent", at: 2, bar: { x: 262, width: 128, seconds: 1 }, time: "3.4 s" },
  { label: "Your approval", icon: UserCheck, color: "warning", at: APPROVED, bar: { x: 394, width: 34, seconds: 0.3 }, time: "Approved" },
  { label: "Send reply", icon: SendHorizontal, color: "node-email", at: APPROVED, bar: { x: 432, width: 40, seconds: 0.5 }, time: "0.6 s" },
];

const step = useSceneSteps([500, 600, 1200, 1500, 550, 900, 3000]);
const status = computed(() => {
  if (step.value >= COMPLETED) return { label: "Completed", color: "success", width: 98 };
  if (step.value === WAITING || step.value === PRESSED) {
    return { label: "Waiting for you", color: "warning", width: 128 };
  }
  return { label: "Running", color: "primary", width: 82 };
});
const cursor = useSceneCursor(step, (current) => (current < WAITING ? [560, 290] : [426, 179]), 900);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="64"
      y="18"
      width="472"
      height="264"
      rx="16"
    />
    <text
      x="86"
      y="47"
    >
      Reply to customers
    </text>
    <ScenePill
      v-bind="status"
      :x="516 - status.width"
      :y="31"
      dot
    />
    <path
      class="scene-divider"
      d="M64 68 H536 M64 240 H536"
    />

    <g
      v-for="(row, index) in ROWS"
      :key="row.label"
      :style="{ '--tone': `var(--${row.color})` }"
    >
      <rect
        class="row__tile"
        x="86"
        :y="79 + index * 40"
        width="26"
        height="26"
        rx="7"
      />
      <component
        :is="row.icon"
        class="row__icon"
        x="92"
        :y="85 + index * 40"
        :size="14"
      />
      <text
        x="122"
        :y="96.5 + index * 40"
      >
        {{ row.label }}
      </text>
      <rect
        class="row__bar"
        :class="{ 'is-on': step >= row.at }"
        :style="{ '--seconds': `${row.bar.seconds}s` }"
        :x="row.bar.x"
        :y="87 + index * 40"
        :width="row.bar.width"
        height="10"
        rx="5"
      />
      <text
        class="scene-muted scene-fade"
        :class="{ 'is-on': step > row.at || step >= COMPLETED }"
        x="516"
        :y="96.5 + index * 40"
        text-anchor="end"
      >
        {{ row.time }}
      </text>
    </g>

    <g
      class="scene-pop"
      :class="{ 'is-on': step === WAITING || step === PRESSED }"
    >
      <rect
        class="approve"
        :class="{ 'is-pressed': step === PRESSED }"
        x="360"
        y="158"
        width="84"
        height="28"
        rx="9"
      />
      <text
        class="approve__text"
        x="402"
        y="176.5"
        text-anchor="middle"
      >
        Approve
      </text>
      <rect
        class="scene-surface"
        x="452"
        y="158"
        width="64"
        height="28"
        rx="9"
      />
      <text
        x="484"
        y="176.5"
        text-anchor="middle"
      >
        Reject
      </text>
    </g>

    <text
      class="scene-muted"
      x="86"
      y="265"
    >
      Started by a new email
    </text>
    <text
      class="scene-muted scene-fade"
      :class="{ 'is-on': step >= COMPLETED }"
      x="516"
      y="265"
      text-anchor="end"
    >
      Total time <tspan class="total">
        4.2 s
      </tspan>
    </text>

    <SceneCursor
      :x="cursor[0]"
      :y="cursor[1]"
      :visible="step === WAITING || step === PRESSED"
      :pressed="step === PRESSED"
    />
  </SceneFrame>
</template>

<style scoped>
.row__tile {
  fill: hsl(var(--tone) / 0.12);
}

.row__icon {
  color: hsl(var(--tone));
}

.row__bar {
  fill: hsl(var(--tone));
  transform: scaleX(0);
  transform-box: fill-box;
  transform-origin: left;
}

.row__bar.is-on {
  transform: none;
  transition: transform var(--seconds) ease-out;
}

.approve {
  fill: hsl(var(--primary));
  transition: fill 0.15s ease;
}

.approve.is-pressed {
  fill: hsl(var(--success));
}

.scene text.approve__text {
  fill: hsl(var(--primary-foreground));
}

.total {
  fill: hsl(var(--foreground));
  font-weight: 700;
}
</style>
