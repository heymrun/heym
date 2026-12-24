<script setup lang="ts">
import { computed } from "vue";
import { Bot } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneHeym from "@/features/welcome-tour/components/scenes/SceneHeym.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import SceneStep from "@/features/welcome-tour/components/scenes/SceneStep.vue";
import type { Light } from "@/features/welcome-tour/scenePaths";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const ASKED = 1;
const SENT = 2;
const FIRST_TASK = 3;
const TASKS = ["Finds the workflow", "Runs Invoice check", "Writes the answer"];
const ANSWERED = FIRST_TASK + TASKS.length;

const step = useSceneSteps([500, 900, 750, 1100, 1300, 1000, 3000]);
const isWorking = computed(() => step.value >= FIRST_TASK && step.value < ANSWERED);
/** The other agent hears about each step while Heym works on it. */
const progress = computed(() => (isWorking.value ? TASKS[step.value - FIRST_TASK] : ""));
const answerLight = computed<Light>(() => (step.value > FIRST_TASK ? "forward" : null));
</script>

<template>
  <SceneFrame>
    <SceneEdge
      :from="[242, 122]"
      :to="[366, 122]"
      :light="step === SENT ? 'forward' : null"
      on
    />
    <SceneEdge
      :key="step"
      :from="[366, 214]"
      :to="[242, 214]"
      :light="answerLight"
      on
    />
    <ScenePill
      :x="280"
      :y="156"
      :width="48"
      label="A2A"
      color="primary"
    />

    <SceneCard
      :x="16"
      :y="36"
      :width="226"
      :height="228"
      color="node-condition"
      :active="step === ASKED || step === SENT"
      plain
    />
    <Bot
      class="other"
      x="32"
      y="50"
      :size="18"
    />
    <text
      x="58"
      y="64"
    >
      Another agent
    </text>
    <path
      class="scene-divider"
      d="M16 82 H242"
    />
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="30"
        :y="104"
        :width="198"
        :lines="['Which invoices are due?']"
        mine
      />
    </g>
    <text
      :key="progress"
      class="scene-muted progress"
      x="44"
      y="172"
    >
      {{ progress }}
    </text>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ANSWERED }"
      :style="{ '--delay': '0.4s' }"
    >
      <SceneBubble
        :x="30"
        :y="196"
        :width="198"
        :lines="['Three are due this week']"
      />
    </g>

    <SceneCard
      :x="366"
      :y="36"
      :width="218"
      :height="228"
      color="primary"
      :active="isWorking"
      plain
    />
    <path
      class="scene-divider"
      d="M366 82 H584"
    />
    <g transform="translate(394 59) scale(0.27)">
      <SceneHeym
        :cx="0"
        :cy="0"
        :working="false"
      />
    </g>
    <text
      x="416"
      y="64"
    >
      Heym Agent
    </text>
    <g
      v-for="(task, index) in TASKS"
      :key="task"
      class="scene-fade"
      :class="{ 'is-on': step >= FIRST_TASK + index }"
    >
      <SceneStep
        :x="386"
        :y="122 + index * 46"
        :label="task"
        :done="step > FIRST_TASK + index"
      />
    </g>
  </SceneFrame>
</template>

<style scoped>
.other {
  color: hsl(var(--node-condition));
}

.progress {
  animation: progress-in 0.3s ease-out;
}

@keyframes progress-in {
  from {
    opacity: 0;
  }
}
</style>
