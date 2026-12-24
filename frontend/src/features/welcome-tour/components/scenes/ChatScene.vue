<script setup lang="ts">
import { computed, type Component } from "vue";
import { Bot, CalendarClock, Mail } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import SceneStep from "@/features/welcome-tour/components/scenes/SceneStep.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const NODES: { x: number; label: string; icon: Component; color: string }[] = [
  { x: 80, label: "Schedule", icon: CalendarClock, color: "node-cron" },
  { x: 238, label: "Agent", icon: Bot, color: "node-agent" },
  { x: 396, label: "Send email", icon: Mail, color: "node-email" },
];

const ASKED = 1;
const SAVING = 2;
// The test runs the nodes one after another.
const TESTING = 3;
const TESTED = TESTING + NODES.length;
const VERIFIED = TESTED + 1;

const step = useSceneSteps([500, 1000, 1500, 650, 900, 650, 700, 3200]);
const rows = computed(() => [
  { label: "Saving the workflow", from: SAVING, until: TESTING },
  { label: "Testing the workflow", from: TESTING, until: TESTED },
  { label: "Finishing", from: TESTED, until: VERIFIED },
]);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="52"
      y="14"
      width="496"
      height="272"
      rx="18"
    />
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="254"
        :y="30"
        :width="278"
        :lines="['Email me a sales summary every Monday']"
        mine
      />
    </g>

    <g
      v-for="(row, index) in rows"
      :key="row.label"
      class="scene-fade"
      :class="{ 'is-on': step >= row.from }"
    >
      <SceneStep
        :x="70"
        :y="88 + index * 25"
        :label="row.label"
        :done="step >= row.until"
      />
    </g>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= VERIFIED }"
    >
      <ScenePill
        :x="168"
        :y="126"
        :width="70"
        label="Verified"
        color="success"
      />
    </g>

    <rect
      class="canvas scene-fade"
      :class="{ 'is-on': step >= SAVING }"
      x="68"
      y="164"
      width="464"
      height="106"
      rx="14"
    />
    <SceneEdge
      v-for="index in NODES.length - 1"
      :key="index"
      :from="[NODES[index - 1].x + 124, 217]"
      :to="[NODES[index].x, 217]"
      :light="step === TESTING + index ? 'forward' : null"
      :on="step >= SAVING"
      :style="{ '--delay': `${0.2 + index * 0.35}s` }"
    />
    <SceneNode
      v-for="(node, index) in NODES"
      :key="node.label"
      class="scene-pop"
      :class="{ 'is-on': step >= SAVING }"
      :style="{ '--delay': `${0.1 + index * 0.35}s` }"
      :x="node.x"
      :y="194"
      :width="124"
      :label="node.label"
      :icon="node.icon"
      :color="node.color"
      :active="step === TESTING + index"
      :done="step > TESTING + index"
    />
  </SceneFrame>
</template>

<style scoped>
.canvas {
  fill: hsl(var(--surface-sunken));
  stroke: hsl(var(--border));
}
</style>
