<script setup lang="ts">
import { computed, type Component } from "vue";
import { Armchair, Building2, MapPin, UserRound } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

interface Fact {
  x: number;
  y: number;
  r: number;
  label: string;
  icon: Component;
  color: string;
  /** The step in which the agent learns it. */
  at: number;
  /** Where its name goes, so that no connection runs through it. */
  labelY: number;
}

const LEARNED = ["I'm Ana from Northwind", "Our office is in Berlin", "I'd like to order a desk"];

const ASKED = 4;
/** The agent follows the connections from the desk to the place it goes to. */
const FIRST_HOP = 5;
const ANSWERED = 9;

const DESK: Fact = { x: 540, y: 196, r: 20, label: "Desk", icon: Armchair, color: "node-condition", at: 3, labelY: 236 };
const ANA: Fact = { x: 358, y: 212, r: 26, label: "Ana", icon: UserRound, color: "node-heym", at: 1, labelY: 258 };
const NORTHWIND: Fact = { x: 320, y: 96, r: 26, label: "Northwind", icon: Building2, color: "node-cron", at: 1, labelY: 58 };
const BERLIN: Fact = { x: 500, y: 82, r: 20, label: "Berlin", icon: MapPin, color: "node-http", at: 2, labelY: 122 };
/** In the order in which the answer is found. */
const FACTS = [DESK, ANA, NORTHWIND, BERLIN];
const LINKS = [
  { from: DESK, to: ANA, label: "ordered by", at: 3 },
  { from: ANA, to: NORTHWIND, label: "works at", at: 1 },
  { from: NORTHWIND, to: BERLIN, label: "is in", at: 2 },
];

const step = useSceneSteps([500, 1300, 1300, 1300, 1200, 450, 450, 450, 450, 3200]);
const hops = computed(() => step.value - FIRST_HOP);
</script>

<template>
  <SceneFrame>
    <g
      v-for="(line, index) in LEARNED"
      :key="line"
      class="scene-pop"
      :class="{ 'is-on': step > index }"
    >
      <SceneBubble
        :x="14"
        :y="22 + index * 44"
        :width="200"
        :lines="[line]"
      />
    </g>
    <text
      class="scene-muted scene-fade"
      :class="{ 'is-on': step >= ASKED }"
      x="114"
      y="173"
      text-anchor="middle"
    >
      A week later
    </text>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="14"
        :y="186"
        :width="200"
        :lines="['Where does the desk go?']"
        mine
      />
    </g>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ANSWERED }"
    >
      <SceneBubble
        :x="14"
        :y="230"
        :width="200"
        :lines="['To Northwind in Berlin']"
      />
    </g>

    <rect
      class="scene-surface"
      x="234"
      y="22"
      width="350"
      height="256"
      rx="18"
    />
    <g
      v-for="(link, index) in LINKS"
      :key="link.label"
      class="link scene-fade"
      :class="{ 'is-on': step >= link.at, 'is-followed': hops > index }"
    >
      <line
        :x1="link.from.x"
        :y1="link.from.y"
        :x2="link.to.x"
        :y2="link.to.y"
      />
      <rect
        :x="(link.from.x + link.to.x) / 2 - link.label.length * 3.4 - 5"
        :y="(link.from.y + link.to.y) / 2 - 9"
        :width="link.label.length * 6.8 + 10"
        height="18"
        rx="9"
      />
      <text
        class="scene-muted"
        :x="(link.from.x + link.to.x) / 2"
        :y="(link.from.y + link.to.y) / 2 + 4"
        text-anchor="middle"
      >
        {{ link.label }}
      </text>
    </g>
    <g
      v-for="(fact, index) in FACTS"
      :key="fact.label"
      class="fact scene-pop"
      :class="{ 'is-on': step >= fact.at, 'is-followed': hops >= index }"
      :style="{ '--tone': `var(--${fact.color})` }"
    >
      <circle
        class="fact__ring"
        :cx="fact.x"
        :cy="fact.y"
        :r="fact.r + 6"
      />
      <circle
        class="fact__dot"
        :cx="fact.x"
        :cy="fact.y"
        :r="fact.r"
      />
      <component
        :is="fact.icon"
        class="fact__icon"
        :x="fact.x - 9"
        :y="fact.y - 9"
        :size="18"
      />
      <text
        :x="fact.x"
        :y="fact.labelY"
        text-anchor="middle"
      >
        {{ fact.label }}
      </text>
    </g>
  </SceneFrame>
</template>

<style scoped>
.link line {
  stroke: hsl(var(--muted-foreground) / 0.45);
  stroke-width: 2;
  transition: stroke 0.3s ease, stroke-width 0.3s ease;
}

.link.is-followed line {
  stroke: hsl(var(--primary));
  stroke-width: 3.5;
}

.link rect {
  fill: hsl(var(--card));
}

.fact__ring {
  fill: hsl(var(--tone) / 0.25);
  opacity: 0;
  transition: opacity 0.3s ease;
}

.fact.is-followed .fact__ring {
  opacity: 1;
}

.fact__dot {
  fill: hsl(var(--tone));
}

.fact__icon {
  color: #fff;
}
</style>
