<script setup lang="ts">
import { computed } from "vue";
import { ArrowUp, Bot, Mails, SendHorizontal, Sheet, Sparkles } from "lucide-vue-next";

import SceneCursor from "@/features/welcome-tour/components/scenes/SceneCursor.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { edgePath, type Point } from "@/features/welcome-tour/scenePaths";
import { useSceneCursor } from "@/features/welcome-tour/useSceneCursor";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";
import { useTypedText } from "@/features/welcome-tour/useTypedText";

const PROMPT = "When an email arrives, draft a reply";
const AGENT_OUT: Point = [368, 139];
const SHEET_IN: Point = [440, 239];

const TYPE = 1;
const NODES = 2;
const REACH = 5;
const DRAG = 6;
const DONE = 7;

const step = useSceneSteps([500, 1900, 550, 550, 800, 1000, 1000, 2800]);

const prompt = useTypedText(step, TYPE, PROMPT, 1500);

const cursor = useSceneCursor(
  step,
  (current) => {
    if (current < REACH) return [470, 296];
    return current === REACH ? AGENT_OUT : SHEET_IN;
  },
  800,
);
const draggedPath = computed(() => edgePath(AGENT_OUT, [cursor.value[0], cursor.value[1]]));
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="130"
      y="22"
      width="340"
      height="42"
      rx="21"
    />
    <Sparkles
      class="prompt__spark"
      x="147"
      y="35"
      :size="16"
    />
    <text
      x="173"
      y="47.5"
    >
      {{ prompt }}<tspan
        v-if="step <= TYPE"
        class="prompt__caret"
      >
        |
      </tspan>
    </text>
    <circle
      class="prompt__send"
      :class="{ 'is-on': step > TYPE }"
      cx="449"
      cy="43"
      r="14"
    />
    <ArrowUp
      class="prompt__arrow"
      :class="{ 'is-on': step > TYPE }"
      x="441"
      y="35"
      :size="16"
    />

    <SceneEdge
      :from="[160, 139]"
      :to="[232, 139]"
      :on="step >= NODES + 1"
    />
    <SceneEdge
      :from="AGENT_OUT"
      :to="[440, 139]"
      :on="step >= NODES + 2"
    />
    <path
      v-if="step === DRAG"
      class="dragged"
      :d="draggedPath"
    />
    <SceneEdge
      v-if="step >= DONE"
      :from="AGENT_OUT"
      :to="SHEET_IN"
      light="forward"
      on
    />

    <SceneNode
      class="scene-pop"
      :class="{ 'is-on': step >= NODES }"
      :x="24"
      :y="116"
      label="New email"
      :icon="Mails"
      color="node-gmail"
    />
    <SceneNode
      class="scene-pop"
      :class="{ 'is-on': step >= NODES + 1 }"
      :x="232"
      :y="116"
      label="Agent"
      :icon="Bot"
      color="node-agent"
    />
    <SceneNode
      class="scene-pop"
      :class="{ 'is-on': step >= NODES + 2 }"
      :x="440"
      :y="116"
      label="Draft reply"
      :icon="SendHorizontal"
      color="node-email"
    />
    <SceneNode
      class="scene-pop"
      :class="{ 'is-on': step >= REACH }"
      :x="440"
      :y="216"
      label="Save to sheet"
      :icon="Sheet"
      color="node-google-sheets"
      :active="step >= DONE"
    />
    <SceneCursor
      :x="cursor[0]"
      :y="cursor[1]"
      :visible="step === REACH || step === DRAG"
      :pressed="step === DRAG"
    />
  </SceneFrame>
</template>

<style scoped>
.prompt__spark {
  color: hsl(var(--primary));
}

.prompt__caret {
  fill: hsl(var(--primary));
  animation: caret-blink 1s steps(2, jump-none) infinite;
}

.prompt__send {
  fill: hsl(var(--muted));
  transition: fill 0.25s ease;
}

.prompt__send.is-on {
  fill: hsl(var(--primary));
}

.prompt__arrow {
  color: hsl(var(--muted-foreground));
  transition: color 0.25s ease;
}

.prompt__arrow.is-on {
  color: hsl(var(--primary-foreground));
}

.dragged {
  fill: none;
  stroke: hsl(var(--primary));
  stroke-width: 2;
}

@keyframes caret-blink {
  from {
    opacity: 1;
  }

  to {
    opacity: 0;
  }
}
</style>
