<script setup lang="ts">
import { BookOpen, Bot, FileCode2, FileText, Sparkles } from "lucide-vue-next";

import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFile from "@/features/welcome-tour/components/scenes/SceneFile.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";
import { useTypedText } from "@/features/welcome-tour/useTypedText";

const PROMPT = "Turn receipts into an expense report";
/** The lines of each file, drawn as bars of this width. */
const FILES = [
  { name: "SKILL.md", icon: FileText, y: 114, lines: [168, 128] },
  { name: "report.py", icon: FileCode2, y: 190, lines: [112, 152] },
];

const TYPE = 1;
const FIRST_FILE = 2;
const HAND_OVER = FIRST_FILE + FILES.length;
const ADDED = HAND_OVER + 1;
const WORKING = ADDED + 1;
const DONE = WORKING + 1;

const step = useSceneSteps([500, 1700, 900, 900, 700, 800, 1000, 3000]);
const prompt = useTypedText(step, TYPE, PROMPT, 1400);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="16"
      y="26"
      width="284"
      height="248"
      rx="16"
    />
    <Sparkles
      class="accent"
      x="32"
      y="39"
      :size="16"
    />
    <text
      x="56"
      y="52"
    >
      AI Build
    </text>
    <path
      class="scene-divider"
      d="M16 66 H300"
    />
    <text
      x="32"
      y="93"
    >
      {{ prompt }}
    </text>
    <g
      v-for="(file, index) in FILES"
      :key="file.name"
      class="scene-pop"
      :class="{ 'is-on': step >= FIRST_FILE + index }"
    >
      <rect
        class="file"
        x="32"
        :y="file.y"
        width="252"
        height="66"
        rx="11"
      />
      <component
        :is="file.icon"
        class="accent"
        x="44"
        :y="file.y + 10"
        :size="14"
      />
      <text
        class="scene-small"
        x="66"
        :y="file.y + 21"
      >
        {{ file.name }}
      </text>
      <rect
        v-for="(width, line) in file.lines"
        :key="line"
        class="file__line"
        :class="{ 'is-on': step >= FIRST_FILE + index }"
        :style="{ '--delay': `${0.15 + line * 0.25}s` }"
        x="44"
        :y="file.y + 35 + line * 13"
        :width="width"
        height="6"
        rx="3"
      />
    </g>

    <SceneEdge
      :from="[300, 150]"
      :to="[372, 101]"
      :light="step === HAND_OVER ? 'forward' : null"
      :on="step >= HAND_OVER"
    />
    <SceneCard
      :x="372"
      :y="46"
      :width="212"
      :height="110"
      color="node-agent"
      :active="step === WORKING"
    />
    <Bot
      class="agent__icon"
      x="388"
      y="61"
      :size="18"
    />
    <text
      x="414"
      y="75"
    >
      Finance agent
    </text>
    <rect
      class="slot"
      :class="{ 'is-filled': step >= ADDED }"
      x="388"
      y="98"
      width="180"
      height="42"
      rx="11"
    />
    <BookOpen
      :class="step >= ADDED ? 'accent' : 'slot__icon'"
      x="402"
      y="111"
      :size="16"
    />
    <text
      :class="{ 'scene-muted': step < ADDED }"
      x="426"
      y="123.5"
    >
      {{ step >= ADDED ? "expense-report" : "Skills" }}
    </text>

    <SceneEdge
      :from="[478, 156]"
      :to="[478, 206]"
      :light="step === DONE ? 'forward' : null"
      :on="step >= DONE"
      vertical
    />
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= DONE }"
    >
      <SceneFile
        :x="372"
        :y="206"
        :width="212"
        name="Expenses March"
        type="XLSX"
        color="node-google-sheets"
        note="Saved to Drive"
      />
    </g>
  </SceneFrame>
</template>

<style scoped>
.accent {
  color: hsl(var(--primary));
}

.file {
  fill: hsl(var(--muted) / 0.5);
  stroke: hsl(var(--border));
}

.file__line {
  fill: hsl(var(--muted-foreground) / 0.35);
  transform: scaleX(0);
  transform-box: fill-box;
  transform-origin: left;
}

.file__line.is-on {
  transform: none;
  transition: transform 0.5s ease-out var(--delay);
}

.agent__icon {
  color: hsl(var(--node-agent));
}

.slot {
  fill: transparent;
  stroke: hsl(var(--muted-foreground) / 0.5);
  stroke-dasharray: 5 4;
  transition: fill 0.3s ease, stroke 0.3s ease;
}

.slot.is-filled {
  fill: hsl(var(--primary) / 0.12);
  stroke: hsl(var(--primary) / 0.6);
  stroke-dasharray: none;
}

.slot__icon {
  color: hsl(var(--muted-foreground));
}
</style>
