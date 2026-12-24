<script setup lang="ts">
import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const MODELS = [
  { x: 306, label: "Model A", score: "75%" },
  { x: 402, label: "Model B", score: "100%" },
  { x: 498, label: "Model C", score: "50%" },
];
const BEST = 1;
/** Each test case with the result of every model. */
const CASES = [
  { label: "Refund question", passed: [true, true, true] },
  { label: "Angry customer", passed: [true, true, false] },
  { label: "Lost parcel", passed: [false, true, true] },
  { label: "Reply in German", passed: [true, true, false] },
];

const SCORED = CASES.length + 1;
const PICKED = SCORED + 1;

const step = useSceneSteps([600, 800, 800, 800, 900, 1000, 3000]);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="36"
      y="18"
      width="528"
      height="264"
      rx="16"
    />
    <rect
      class="best scene-fade"
      :class="{ 'is-on': step >= PICKED }"
      :x="MODELS[BEST].x - 42"
      y="26"
      width="84"
      height="248"
      rx="14"
    />
    <text
      class="scene-muted"
      x="58"
      y="47"
    >
      Test cases
    </text>
    <text
      v-for="model in MODELS"
      :key="model.label"
      :x="model.x"
      y="47"
      text-anchor="middle"
    >
      {{ model.label }}
    </text>
    <path
      class="scene-divider"
      d="M36 64 H564 M36 226 H564"
    />

    <g
      v-for="(item, row) in CASES"
      :key="item.label"
    >
      <text
        x="58"
        :y="90.5 + row * 39"
      >
        {{ item.label }}
      </text>
      <SceneCheck
        v-for="(model, column) in MODELS"
        :key="model.label"
        class="scene-pop"
        :class="{ 'is-on': step > row }"
        :style="{ '--delay': `${column * 0.12}s` }"
        :cx="model.x"
        :cy="86 + row * 39"
        :failed="!item.passed[column]"
        soft
      />
    </g>

    <text
      x="58"
      y="258.5"
    >
      Passed
    </text>
    <g
      v-for="(model, index) in MODELS"
      :key="model.label"
      class="scene-pop"
      :class="{ 'is-on': step >= SCORED }"
      :style="{ '--delay': `${index * 0.12}s` }"
    >
      <ScenePill
        :x="model.x - 28"
        :y="242"
        :width="56"
        :label="model.score"
        :color="index === BEST ? 'success' : 'muted-foreground'"
      />
    </g>
  </SceneFrame>
</template>

<style scoped>
.best {
  fill: hsl(var(--success) / 0.1);
  stroke: hsl(var(--success) / 0.55);
  stroke-width: 1.5;
}
</style>
