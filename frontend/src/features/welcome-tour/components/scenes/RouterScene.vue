<script setup lang="ts">
import { computed, type Component } from "vue";
import { Image, Scale, Split, Zap } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface Model {
  label: string;
  /** When the router picks it, in the words of the person who set it up. */
  note: string;
  icon: Component;
  color: string;
}

const ROUTES: { y: number; request: string; model: Model }[] = [
  {
    y: 65,
    request: "Translate this line",
    model: { label: "Fast model", note: "For short tasks", icon: Zap, color: "node-http" },
  },
  {
    y: 150,
    request: "Review this contract",
    model: { label: "Strong model", note: "For hard questions", icon: Scale, color: "node-cron" },
  },
  {
    y: 235,
    request: "What is in this photo?",
    model: { label: "Vision model", note: "For images", icon: Image, color: "node-condition" },
  },
];

// Each request takes three steps: it comes in, the router decides, the model gets it.
const step = useSceneSteps([500, 900, 550, 850, 900, 550, 850, 900, 550, 850, 2600]);
const isRunning = computed(() => step.value > 0 && step.value <= ROUTES.length * 3);
const route = computed(() => (isRunning.value ? Math.floor((step.value - 1) / 3) : -1));
const phase = computed(() => (step.value - 1) % 3);
</script>

<template>
  <SceneFrame>
    <template
      v-for="(item, index) in ROUTES"
      :key="item.request"
    >
      <SceneEdge
        :from="[204, item.y]"
        :to="[250, 150]"
        :light="route === index && phase === 0 ? 'forward' : null"
        :on="step > index * 3"
      />
      <SceneEdge
        :from="[350, 150]"
        :to="[400, item.y]"
        :light="route === index && phase === 2 ? 'forward' : null"
        on
      />
      <g
        class="scene-pop"
        :class="{ 'is-on': step > index * 3 }"
      >
        <SceneBubble
          :x="14"
          :y="item.y - 18"
          :width="190"
          :lines="[item.request]"
          mine
        />
      </g>
      <SceneNode
        v-bind="item.model"
        :x="400"
        :y="item.y - 23"
        :width="184"
        :active="route === index && phase === 2"
        :done="step > index * 3 + 3"
        plain
      />
    </template>

    <SceneCard
      :x="250"
      :y="100"
      :width="100"
      :height="100"
      :radius="24"
      color="primary"
      :active="isRunning && phase === 1"
      plain
    />
    <g
      class="router"
      :class="{ 'is-deciding': isRunning && phase === 1 }"
    >
      <Split
        x="284"
        y="118"
        :size="32"
      />
    </g>
    <text
      x="300"
      y="177"
      text-anchor="middle"
    >
      Auto
    </text>
  </SceneFrame>
</template>

<style scoped>
.router {
  color: hsl(var(--primary));
  transform-box: fill-box;
  transform-origin: center;
  transition: transform 0.35s cubic-bezier(0.34, 1.6, 0.64, 1);
}

.router.is-deciding {
  transform: scale(1.18);
}
</style>
