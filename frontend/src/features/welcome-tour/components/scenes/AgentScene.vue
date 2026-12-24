<script setup lang="ts">
import { computed, type Component } from "vue";
import { BookOpen, Bot, Brain, Mail, MessageSquare, Server, Sheet, Users } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneCard from "@/features/welcome-tour/components/scenes/SceneCard.vue";
import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { edgePath, type Light, type Point } from "@/features/welcome-tour/scenePaths";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface Part {
  x: number;
  y: number;
  label: string;
  status: string;
  icon: Component;
}

/** What sits inside the agent. */
const PARTS: Part[] = [
  { x: 188, y: 158, label: "Memory", status: "Remembers the customer", icon: Brain },
  { x: 304, y: 158, label: "Skills", status: "Follows the support skill", icon: BookOpen },
  { x: 188, y: 198, label: "MCP servers", status: "Looks up the order", icon: Server },
  { x: 304, y: 198, label: "Sub-agents", status: "Asks the shipping agent", icon: Users },
];
/** Nodes on the canvas that the agent uses as its tools. */
const TOOLS: { x: number; label: string; icon: Component; color: string }[] = [
  { x: 96, label: "Sheets", icon: Sheet, color: "node-google-sheets" },
  { x: 238, label: "Email", icon: Mail, color: "node-email" },
  { x: 380, label: "Slack", icon: MessageSquare, color: "node-slack" },
];
const USED_TOOL = 1;
const TOOLS_HANDLE: Point = [300, 106];

const ASKED = 1;
const FIRST_PART = 2;
const CALL_TOOL = FIRST_PART + PARTS.length;
const TOOL_ANSWERS = CALL_TOOL + 1;
const ANSWERED = CALL_TOOL + 2;

const step = useSceneSteps([600, 800, 950, 950, 950, 950, 750, 750, 3000]);
const isWorking = computed(() => step.value >= FIRST_PART && step.value < ANSWERED);
const status = computed(() => {
  if (step.value < FIRST_PART) return "";
  if (step.value >= ANSWERED) return "Done";
  return PARTS[step.value - FIRST_PART]?.status ?? "Writes to the customer";
});

function toolHandle(tool: { x: number }): Point {
  return [tool.x + 62, 64];
}

function lightOf(index: number): Light {
  if (index !== USED_TOOL) return null;
  if (step.value === CALL_TOOL) return "forward";
  return step.value === TOOL_ANSWERS ? "back" : null;
}
</script>

<template>
  <SceneFrame>
    <template
      v-for="(tool, index) in TOOLS"
      :key="tool.label"
    >
      <path
        class="tool-line"
        :d="edgePath(TOOLS_HANDLE, toolHandle(tool), true)"
      />
      <SceneEdge
        :from="TOOLS_HANDLE"
        :to="toolHandle(tool)"
        :light="lightOf(index)"
        :on="false"
        vertical
      />
      <SceneNode
        :x="tool.x"
        :y="18"
        :width="124"
        :label="tool.label"
        :icon="tool.icon"
        :color="tool.color"
        :active="lightOf(index) !== null"
        :done="index === USED_TOOL && step >= ANSWERED"
      />
      <circle
        class="tool-handle"
        :cx="tool.x + 62"
        cy="64"
        r="4"
      />
    </template>

    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="14"
        :y="162"
        :width="148"
        :lines="['Where is my order?']"
        mine
      />
    </g>

    <SceneCard
      :x="178"
      :y="106"
      :width="244"
      :height="164"
      color="node-agent"
      :active="isWorking"
    />
    <circle
      class="tool-handle"
      cx="300"
      cy="106"
      r="4"
    />
    <text
      class="scene-muted"
      x="309"
      y="85"
    >
      tools
    </text>
    <Bot
      class="agent__icon"
      x="192"
      y="124"
      :size="18"
    />
    <text
      x="218"
      y="138"
    >
      Support agent
    </text>
    <SceneCheck
      class="scene-pop"
      :class="{ 'is-on': step >= ANSWERED }"
      :cx="404"
      :cy="133"
    />

    <g
      v-for="(part, index) in PARTS"
      :key="part.label"
      class="part"
      :class="{ 'is-on': step === FIRST_PART + index }"
    >
      <rect
        :x="part.x"
        :y="part.y"
        width="108"
        height="32"
        rx="9"
      />
      <component
        :is="part.icon"
        :x="part.x + 9"
        :y="part.y + 9"
        :size="14"
      />
      <text
        class="scene-small"
        :x="part.x + 30"
        :y="part.y + 20.2"
      >
        {{ part.label }}
      </text>
    </g>
    <text
      :key="status"
      class="scene-muted status"
      x="300"
      y="254"
      text-anchor="middle"
    >
      {{ status }}
    </text>

    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ANSWERED }"
    >
      <SceneBubble
        :x="436"
        :y="153"
        :width="152"
        :lines="['It arrives tomorrow', 'Email sent']"
      />
    </g>
  </SceneFrame>
</template>

<style scoped>
/* The violet dashes of a tool connection on the canvas. */
.tool-line {
  fill: none;
  stroke: hsl(var(--primary) / 0.7);
  stroke-width: 1.5;
  stroke-dasharray: 6 4;
}

.tool-handle {
  fill: hsl(var(--primary));
  stroke: hsl(var(--card));
  stroke-width: 1.5;
}

.agent__icon {
  color: hsl(var(--node-agent));
}

.part {
  color: hsl(var(--muted-foreground));
  transition: color 0.25s ease;
}

.part rect {
  fill: hsl(var(--muted) / 0.6);
  stroke: hsl(var(--border));
  transition: fill 0.25s ease, stroke 0.25s ease;
}

.part.is-on {
  color: hsl(var(--primary));
}

.part.is-on rect {
  fill: hsl(var(--primary) / 0.14);
  stroke: hsl(var(--primary) / 0.6);
}

.status {
  animation: status-in 0.3s ease-out;
}

@keyframes status-in {
  from {
    opacity: 0;
  }
}
</style>
