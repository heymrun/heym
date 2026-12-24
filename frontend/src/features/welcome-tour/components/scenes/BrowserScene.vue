<script setup lang="ts">
import { computed } from "vue";
import { Download, FileText, Lock, Package } from "lucide-vue-next";

import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneCursor from "@/features/welcome-tour/components/scenes/SceneCursor.vue";
import SceneFile from "@/features/welcome-tour/components/scenes/SceneFile.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import SceneStep from "@/features/welcome-tour/components/scenes/SceneStep.vue";
import type { Point } from "@/features/welcome-tour/scenePaths";
import { useSceneCursor } from "@/features/welcome-tour/useSceneCursor";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const ORDERS = ["Order 2071", "Order 2058", "Order 2033"];
const INVOICES = ["November", "October", "September"];
const PRICES = ["$48.00", "$36.50", "$52.00"];

const ASKED = 1;
const PAGE_OPENS = 2;
const TO_INVOICES = 3;
const ON_INVOICES = 4;
const TO_DOWNLOAD = 5;
const ON_DOWNLOAD = 6;
const SAVED = 7;

const TASKS = [
  { label: "Opens the shop", from: PAGE_OPENS, until: TO_INVOICES },
  { label: "Goes to Invoices", from: TO_INVOICES, until: TO_DOWNLOAD },
  { label: "Saves the PDF", from: TO_DOWNLOAD, until: SAVED },
];

const step = useSceneSteps([500, 1200, 1200, 900, 800, 900, 900, 3000]);
const showsInvoices = computed(() => step.value >= ON_INVOICES);
const rows = computed(() => (showsInvoices.value ? INVOICES : ORDERS));

function pointAt(current: number): Point {
  if (current < TO_INVOICES) return [430, 262];
  return current < TO_DOWNLOAD ? [328, 121] : [560, 167];
}
const cursor = useSceneCursor(step, pointAt, 800);
</script>

<template>
  <SceneFrame>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="14"
        :y="32"
        :width="186"
        :lines="['@Shop Bot, download', 'last month\'s invoice']"
        mine
      />
    </g>
    <g
      v-for="(task, index) in TASKS"
      :key="task.label"
      class="scene-fade"
      :class="{ 'is-on': step >= task.from }"
    >
      <SceneStep
        :x="24"
        :y="113 + index * 27"
        :label="task.label"
        :done="step >= task.until"
      />
    </g>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= SAVED }"
    >
      <SceneFile
        :x="14"
        :y="196"
        :width="186"
        name="Invoice.pdf"
        type="PDF"
        color="node-gmail"
        note="Saved to Drive"
      />
    </g>

    <rect
      class="scene-surface"
      x="216"
      y="24"
      width="370"
      height="252"
      rx="14"
    />
    <circle
      v-for="x in [234, 247, 260]"
      :key="x"
      class="window__dot"
      :cx="x"
      cy="43"
      r="4"
    />
    <rect
      class="window__address"
      x="276"
      y="32"
      width="222"
      height="22"
      rx="11"
    />
    <Lock
      class="window__lock"
      x="287"
      y="37.5"
      :size="11"
    />
    <text
      class="scene-muted"
      x="304"
      y="47.2"
    >
      shop.example.com
    </text>
    <ScenePill
      :x="512"
      :y="31"
      :width="62"
      label="Live"
      color="success"
      dot
    />
    <path
      class="scene-divider"
      d="M216 62 H586"
    />

    <g
      class="scene-fade"
      :class="{ 'is-on': step >= PAGE_OPENS }"
    >
      <text
        x="236"
        y="89"
      >
        My account
      </text>
      <ScenePill
        :x="446"
        :y="73"
        :width="124"
        label="Signed in as you"
        color="success"
      />
      <text
        :class="{ 'scene-muted': showsInvoices }"
        x="236"
        y="123"
      >
        Orders
      </text>
      <text
        :class="{ 'scene-muted': !showsInvoices }"
        x="304"
        y="123"
      >
        Invoices
      </text>
      <path
        class="scene-divider"
        d="M216 134 H586"
      />
      <rect
        class="page__tab"
        :x="showsInvoices ? 304 : 236"
        y="132"
        :width="showsInvoices ? 54 : 44"
        height="3"
        rx="1.5"
      />
      <g
        v-for="(row, index) in rows"
        :key="row"
        class="page__row"
      >
        <component
          :is="showsInvoices ? FileText : Package"
          class="page__icon"
          x="236"
          :y="152 + index * 40"
          :size="16"
        />
        <text
          x="262"
          :y="164.5 + index * 40"
        >
          {{ row }}
        </text>
        <text
          class="scene-muted"
          x="524"
          :y="164.5 + index * 40"
          text-anchor="end"
        >
          {{ PRICES[index] }}
        </text>
        <g
          v-if="showsInvoices"
          class="page__download"
          :class="{ 'is-used': index === 0 && step >= ON_DOWNLOAD }"
        >
          <rect
            x="540"
            :y="146 + index * 40"
            width="30"
            height="28"
            rx="8"
          />
          <Download
            x="548"
            :y="153 + index * 40"
            :size="14"
          />
        </g>
      </g>
    </g>

    <SceneCursor
      :x="cursor[0]"
      :y="cursor[1]"
      :visible="step >= PAGE_OPENS"
      :pressed="step === ON_INVOICES || step === ON_DOWNLOAD"
    />
  </SceneFrame>
</template>

<style scoped>
.window__dot {
  fill: hsl(var(--muted-foreground) / 0.35);
}

.window__address {
  fill: hsl(var(--muted));
}

.window__lock,
.page__icon {
  color: hsl(var(--muted-foreground));
}

.page__tab {
  fill: hsl(var(--primary));
}

.page__row {
  animation: page-row 0.3s ease-out;
}

.page__download {
  color: hsl(var(--foreground));
}

.page__download rect {
  fill: hsl(var(--muted));
}

.page__download.is-used {
  color: hsl(var(--primary-foreground));
}

.page__download.is-used rect {
  fill: hsl(var(--primary));
}

@keyframes page-row {
  from {
    opacity: 0;
  }
}
</style>
