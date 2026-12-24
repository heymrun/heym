<script setup lang="ts">
import type { Component } from "vue";
import {
  BarChart3,
  CalendarClock,
  HardDrive,
  Key,
  LayoutDashboard,
  LayoutTemplate,
  SquareKanban,
  Table2,
  Users,
  Variable,
} from "lucide-vue-next";

import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const SCREENS: { label: string; note: string; icon: Component; color: string }[] = [
  { label: "Board", note: "Cards that run workflows", icon: SquareKanban, color: "node-heym" },
  { label: "Scheduled", note: "When your workflows run next", icon: CalendarClock, color: "node-cron" },
  { label: "Dashboard", note: "Charts from your data", icon: LayoutDashboard, color: "node-condition" },
  { label: "DataTable", note: "Tables for your workflows", icon: Table2, color: "node-datatable" },
  { label: "Drive", note: "Files your workflows make", icon: HardDrive, color: "node-drive" },
  { label: "Templates", note: "Ready workflows to start from", icon: LayoutTemplate, color: "node-slack" },
  { label: "Credentials", note: "Your API keys and sign-ins", icon: Key, color: "warning" },
  { label: "Variables", note: "Values for all your workflows", icon: Variable, color: "node-set" },
  { label: "Analytics", note: "Runs, speed and errors", icon: BarChart3, color: "node-http" },
  { label: "Teams", note: "Share work with your team", icon: Users, color: "node-agent" },
];

const FIRST = 1;
const step = useSceneSteps([200, 1500, ...SCREENS.slice(1).map(() => 800)], FIRST);
</script>

<template>
  <SceneFrame>
    <SceneNode
      v-for="(screen, index) in SCREENS"
      :key="screen.label"
      v-bind="screen"
      class="scene-pop"
      :class="{ 'is-on': step >= FIRST }"
      :style="{ '--delay': `${index * 0.06}s` }"
      :x="24 + (index % 2) * 284"
      :y="11 + Math.floor(index / 2) * 58"
      :width="268"
      :active="step === FIRST + index"
      plain
    />
  </SceneFrame>
</template>
