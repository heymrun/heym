<script setup lang="ts">
import { computed, type Component } from "vue";
import { Bot, CalendarClock, Globe, Mails, MessageSquare, SendHorizontal, Settings2 } from "lucide-vue-next";

import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface Trigger {
  y: number;
  label: string;
  time: string;
  icon: Component;
  color: string;
}

const TRIGGERS: Trigger[] = [
  { y: 27, label: "Schedule", time: "07:00", icon: CalendarClock, color: "node-cron" },
  { y: 94, label: "New email", time: "10:42", icon: Mails, color: "node-gmail" },
  { y: 161, label: "API call", time: "16:15", icon: Globe, color: "node-http" },
  { y: 228, label: "Chat", time: "23:08", icon: MessageSquare, color: "node-slack" },
];
const STEPS_IN_WORKFLOW: { icon: Component; color: string }[] = [
  { icon: Settings2, color: "node-set" },
  { icon: Bot, color: "node-agent" },
  { icon: SendHorizontal, color: "node-email" },
];

// Each trigger takes three steps: it starts the workflow, the workflow runs, the run is listed.
const step = useSceneSteps([600, 700, 900, 650, 700, 900, 650, 700, 900, 650, 700, 900, 650, 2600]);
const run = computed(() => (step.value > 0 && step.value < 13 ? Math.floor((step.value - 1) / 3) : -1));
const phase = computed(() => (step.value - 1) % 3);

function isListed(index: number): boolean {
  return step.value >= index * 3 + 3;
}
</script>

<template>
  <SceneFrame>
    <template
      v-for="(trigger, index) in TRIGGERS"
      :key="trigger.label"
    >
      <SceneEdge
        :from="[148, trigger.y + 23]"
        :to="[214, 150]"
        :light="run === index && phase === 0 ? 'forward' : null"
        on
      />
      <SceneNode
        :x="16"
        :y="trigger.y"
        :width="132"
        :label="trigger.label"
        :icon="trigger.icon"
        :color="trigger.color"
        :active="run === index && phase === 0"
      />
    </template>
    <SceneEdge
      :from="[362, 150]"
      :to="[408, 150]"
      :light="run >= 0 && phase === 2 ? 'forward' : null"
      on
    />

    <g :class="{ 'is-running': run >= 0 && phase === 1 }">
      <SceneCard
        :x="214"
        :y="102"
        :width="148"
        :height="96"
        color="primary"
        :active="run >= 0 && phase === 1"
        plain
      />
      <text
        x="288"
        y="127"
        text-anchor="middle"
      >
        Your workflow
      </text>
      <path
        class="workflow__line"
        d="M246 163 H330"
      />
      <g
        v-for="(item, index) in STEPS_IN_WORKFLOW"
        :key="index"
        class="workflow__step"
        :style="{ '--tone': `var(--${item.color})`, '--delay': `${index * 0.22}s` }"
      >
        <rect
          class="scene-surface"
          :x="230 + index * 42"
          y="147"
          width="32"
          height="32"
          rx="9"
        />
        <rect
          class="workflow__tint"
          :x="230 + index * 42"
          y="147"
          width="32"
          height="32"
          rx="9"
        />
        <component
          :is="item.icon"
          class="workflow__icon"
          :x="238 + index * 42"
          y="155"
          :size="16"
        />
      </g>
    </g>

    <rect
      class="scene-surface"
      x="408"
      y="46"
      width="176"
      height="216"
      rx="16"
    />
    <text
      x="426"
      y="73"
    >
      Runs
    </text>
    <path
      class="scene-divider"
      d="M408 88 H584"
    />
    <g
      v-for="(trigger, index) in TRIGGERS"
      :key="trigger.label"
      class="scene-pop"
      :class="{ 'is-on': isListed(index) }"
    >
      <SceneCheck
        :cx="434"
        :cy="111 + index * 39"
        soft
      />
      <text
        x="452"
        :y="115.5 + index * 39"
      >
        {{ trigger.label }}
      </text>
      <text
        class="scene-muted"
        x="566"
        :y="115.5 + index * 39"
        text-anchor="end"
      >
        {{ trigger.time }}
      </text>
    </g>
  </SceneFrame>
</template>

<style scoped>
.workflow__line {
  stroke: hsl(var(--muted-foreground) / 0.45);
  stroke-width: 2;
}

.workflow__step {
  transform-box: fill-box;
  transform-origin: center;
}

.is-running .workflow__step {
  animation: step-bounce 0.4s ease-out var(--delay) both;
}

.workflow__tint {
  fill: hsl(var(--tone) / 0.12);
  stroke: hsl(var(--tone) / 0.6);
}

.workflow__icon {
  color: hsl(var(--tone));
}

@keyframes step-bounce {
  50% {
    transform: scale(1.18);
  }
}
</style>
