<script setup lang="ts">
import { computed, type Component } from "vue";
import { Coins, MessageCircle, Server, Sparkles, Timer, UserRound } from "lucide-vue-next";

import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface TraceStep {
  label: string;
  icon: Component;
  color: string;
  time: string;
  heading: string;
  lines: string[];
  /** What the whole call has used by the end of this step. */
  total: { time: string; tokens: string; cost: string };
}

const STEPS: TraceStep[] = [
  {
    label: "Question",
    icon: UserRound,
    color: "node-cron",
    time: "",
    heading: "What the customer asked",
    lines: ["Where is my order 2071?"],
    total: { time: "0.0 s", tokens: "0 tokens", cost: "$0.000" },
  },
  {
    label: "Model",
    icon: Sparkles,
    color: "primary",
    time: "0.9 s",
    heading: "What the model decided",
    lines: ["Call the tool find_order", "with order 2071"],
    total: { time: "0.9 s", tokens: "820 tokens", cost: "$0.003" },
  },
  {
    label: "Tool call",
    icon: Server,
    color: "node-condition",
    time: "0.4 s",
    heading: "What the tool returned",
    lines: ["status: shipped", "carrier: Example Post", "arrives: tomorrow"],
    total: { time: "1.3 s", tokens: "820 tokens", cost: "$0.003" },
  },
  {
    label: "Answer",
    icon: MessageCircle,
    color: "success",
    time: "0.8 s",
    heading: "What the customer got",
    lines: ["Your order is on its way.", "It arrives tomorrow."],
    total: { time: "2.1 s", tokens: "1,240 tokens", cost: "$0.004" },
  },
];

const step = useSceneSteps([500, 1600, 1700, 2000, 3400]);
const current = computed(() => STEPS[Math.max(step.value - 1, 0)]);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="24"
      y="18"
      width="552"
      height="264"
      rx="16"
    />
    <text
      x="44"
      y="46"
    >
      Support agent
    </text>
    <ScenePill
      :x="292"
      :y="30"
      :width="68"
      :label="current.total.time"
      :icon="Timer"
      color="node-cron"
    />
    <ScenePill
      :x="368"
      :y="30"
      :width="108"
      :label="current.total.tokens"
      :icon="Sparkles"
      color="primary"
    />
    <ScenePill
      :x="484"
      :y="30"
      :width="76"
      :label="current.total.cost"
      :icon="Coins"
      color="success"
    />
    <path
      class="scene-divider"
      d="M24 66 H576 M232 66 V282"
    />

    <g
      v-for="(item, index) in STEPS"
      :key="item.label"
      class="scene-pop row"
      :class="{ 'is-on': step > index, 'is-current': item === current }"
      :style="{ '--tone': `var(--${item.color})` }"
    >
      <path
        v-if="index > 0"
        class="row__line"
        :d="`M57 ${64 + index * 51} v22`"
      />
      <rect
        class="row__mark"
        x="36"
        :y="78 + index * 51"
        width="184"
        height="42"
        rx="11"
      />
      <rect
        class="row__tile"
        x="44"
        :y="86 + index * 51"
        width="26"
        height="26"
        rx="8"
      />
      <component
        :is="item.icon"
        class="row__icon"
        x="50"
        :y="92 + index * 51"
        :size="14"
      />
      <text
        x="80"
        :y="103.5 + index * 51"
      >
        {{ item.label }}
      </text>
      <text
        class="scene-muted"
        x="210"
        :y="103.5 + index * 51"
        text-anchor="end"
      >
        {{ item.time }}
      </text>
    </g>

    <g
      v-if="step > 0"
      :key="current.label"
      class="detail"
    >
      <text
        class="scene-muted"
        x="252"
        y="96"
      >
        {{ current.heading }}
      </text>
      <rect
        class="detail__box"
        x="252"
        y="110"
        width="304"
        :height="24 + current.lines.length * 24"
        rx="12"
      />
      <text
        v-for="(line, index) in current.lines"
        :key="line"
        x="270"
        :y="138.5 + index * 24"
      >
        {{ line }}
      </text>
    </g>
  </SceneFrame>
</template>

<style scoped>
.row__line {
  stroke: hsl(var(--muted-foreground) / 0.45);
  stroke-width: 2;
}

.row__mark {
  fill: hsl(var(--primary) / 0.1);
  opacity: 0;
  transition: opacity 0.3s ease;
}

.row.is-current .row__mark {
  opacity: 1;
}

.row__tile {
  fill: color-mix(in srgb, hsl(var(--tone)) 14%, hsl(var(--card)));
}

.row__icon {
  color: hsl(var(--tone));
}

.detail {
  animation: detail-in 0.35s ease-out;
}

.detail__box {
  fill: hsl(var(--muted) / 0.5);
  stroke: hsl(var(--border));
}

@keyframes detail-in {
  from {
    opacity: 0;
    transform: translateX(8px);
  }
}
</style>
