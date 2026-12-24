<script setup lang="ts">
import { computed, type Component } from "vue";
import { CalendarClock, FileText, Mails, MessageSquare, SendHorizontal, Sheet } from "lucide-vue-next";

import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import SceneHeym from "@/features/welcome-tour/components/scenes/SceneHeym.vue";
import SceneNode from "@/features/welcome-tour/components/scenes/SceneNode.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface End {
  label: string;
  icon: Component;
  color: string;
}

const ROWS: { y: number; source: End; result: End }[] = [
  {
    y: 44,
    source: { label: "New email", icon: Mails, color: "node-gmail" },
    result: { label: "Reply sent", icon: SendHorizontal, color: "node-email" },
  },
  {
    y: 131,
    source: { label: "Message", icon: MessageSquare, color: "node-slack" },
    result: { label: "Sheet updated", icon: Sheet, color: "node-google-sheets" },
  },
  {
    y: 218,
    source: { label: "Schedule", icon: CalendarClock, color: "node-cron" },
    result: { label: "Report ready", icon: FileText, color: "node-heym" },
  },
];

const CONNECTED = 1;
const FIRST_ROW = 2;
const ALL_DONE = FIRST_ROW + ROWS.length * 3;

// Each row takes three steps: a light comes in, Heym works, a light goes out.
const step = useSceneSteps([400, 1300, 650, 450, 750, 650, 450, 750, 650, 450, 750, 2400], CONNECTED);
const row = computed(() => Math.floor((step.value - FIRST_ROW) / 3));
const phase = computed(() => (step.value - FIRST_ROW) % 3);
const isRunning = computed(() => step.value >= FIRST_ROW && step.value < ALL_DONE);
</script>

<template>
  <SceneFrame>
    <template
      v-for="(item, index) in ROWS"
      :key="item.y"
    >
      <SceneEdge
        :from="[164, item.y + 23]"
        :to="[258, 154]"
        :light="isRunning && row === index && phase === 0 ? 'forward' : null"
        :style="{ '--delay': `${0.15 + index * 0.08}s` }"
        :on="step >= CONNECTED"
      />
      <SceneEdge
        :from="[342, 154]"
        :to="[436, item.y + 23]"
        :light="isRunning && row === index && phase === 2 ? 'forward' : null"
        :style="{ '--delay': `${0.35 + index * 0.08}s` }"
        :on="step >= CONNECTED"
      />
      <SceneNode
        v-bind="item.source"
        class="scene-pop"
        :class="{ 'is-on': step >= CONNECTED }"
        :style="{ '--delay': `${index * 0.08}s` }"
        :width="148"
        :x="16"
        :y="item.y"
        :active="isRunning && row === index && phase === 0"
      />
      <SceneNode
        v-bind="item.result"
        class="scene-pop"
        :class="{ 'is-on': step >= CONNECTED }"
        :style="{ '--delay': `${0.6 + index * 0.08}s` }"
        :width="148"
        :x="436"
        :y="item.y"
        :done="step >= FIRST_ROW + index * 3 + 3"
      />
    </template>

    <SceneHeym
      :cx="300"
      :cy="154"
      :working="isRunning && phase === 1"
    />
  </SceneFrame>
</template>
