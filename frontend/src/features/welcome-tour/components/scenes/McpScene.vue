<script setup lang="ts">
import { computed, type Component } from "vue";
import { Contact, FileText, Gem, Github, Lock, MessageCircle, Sparkles } from "lucide-vue-next";

import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneHeym from "@/features/welcome-tour/components/scenes/SceneHeym.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import type { Light, Point } from "@/features/welcome-tour/scenePaths";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface End {
  label: string;
  icon: Component;
  color: string;
}

/** Each row: who asks Heym, and which MCP server a Heym agent asks for it. */
const ROWS: { y: number; client: End; server: End }[] = [
  {
    y: 60,
    client: { label: "Claude", icon: Sparkles, color: "node-condition" },
    server: { label: "GitHub", icon: Github, color: "foreground" },
  },
  {
    y: 127,
    client: { label: "ChatGPT", icon: MessageCircle, color: "node-http" },
    server: { label: "Notion", icon: FileText, color: "foreground" },
  },
  {
    y: 194,
    client: { label: "Gemini", icon: Gem, color: "node-cron" },
    server: { label: "Your CRM", icon: Contact, color: "node-slack" },
  },
];
const HEYM_LEFT: Point = [258, 150];
const HEYM_RIGHT: Point = [342, 150];

// The question goes from the client through Heym to the server, the answer comes back the same way.
const HOPS = 4;
const REST = 1 + ROWS.length * HOPS;

const step = useSceneSteps([500, ...Array.from({ length: REST - 1 }, () => 650), 2600]);
const row = computed(() => Math.floor((step.value - 1) / HOPS));
const hop = computed(() => (step.value >= 1 && step.value < REST ? (step.value - 1) % HOPS : -1));

function clientLight(index: number): Light {
  if (row.value !== index) return null;
  if (hop.value === 0) return "forward";
  return hop.value === 3 ? "back" : null;
}

function serverLight(index: number): Light {
  if (row.value !== index) return null;
  if (hop.value === 1) return "forward";
  return hop.value === 2 ? "back" : null;
}
</script>

<template>
  <SceneFrame>
    <text
      class="scene-muted"
      x="84"
      y="40"
      text-anchor="middle"
    >
      Use your workflows
    </text>
    <text
      class="scene-muted"
      x="516"
      y="40"
      text-anchor="middle"
    >
      Give your agents tools
    </text>

    <template
      v-for="(item, index) in ROWS"
      :key="item.y"
    >
      <SceneEdge
        :from="[152, item.y + 23]"
        :to="HEYM_LEFT"
        :light="clientLight(index)"
        on
      />
      <SceneEdge
        :from="HEYM_RIGHT"
        :to="[448, item.y + 23]"
        :light="serverLight(index)"
        on
      />
      <SceneNode
        v-bind="item.client"
        :x="16"
        :y="item.y"
        :active="clientLight(index) !== null"
        :done="step > (index + 1) * HOPS"
        plain
      />
      <SceneNode
        v-bind="item.server"
        :x="448"
        :y="item.y"
        :active="serverLight(index) !== null"
        plain
      />
    </template>
    <SceneHeym
      :cx="300"
      :cy="150"
      :working="hop === 1 || hop === 3"
    />

    <ScenePill
      v-for="x in [164, 362]"
      :key="x"
      :x="x"
      :y="138"
      :width="74"
      label="OAuth"
      :icon="Lock"
      color="success"
    />
  </SceneFrame>
</template>
