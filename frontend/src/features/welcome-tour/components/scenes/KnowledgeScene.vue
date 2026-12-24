<script setup lang="ts">
import SceneBubble from "@/features/welcome-tour/components/scenes/SceneBubble.vue";
import SceneEdge from "@/features/welcome-tour/components/scenes/SceneEdge.vue";
import SceneFile from "@/features/welcome-tour/components/scenes/SceneFile.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";

const DOCUMENTS = [
  { y: 44, name: "Refunds", type: "PDF", color: "node-gmail" },
  { y: 126, name: "Price list", type: "XLSX", color: "node-google-sheets" },
  { y: 208, name: "Team call", type: "MP3", color: "node-heym" },
];
/** Every document becomes many small passages; the dots of one color belong to one document. */
const PASSAGES = Array.from({ length: 36 }, (_, index) => ({
  x: 253 + (index % 6) * 19,
  y: 103 + Math.floor(index / 6) * 19,
  document: (index + Math.floor(index / 6)) % DOCUMENTS.length,
  delay: `${(index % 7) * 0.05}s`,
}));
/** Passages of the first document that answer the question. */
const MATCHES = new Set([8, 16, 21, 29]);

const ASKED = 5;
const SEARCHING = 6;
const FOUND = 7;
const ANSWERED = 8;

const step = useSceneSteps([600, 700, 700, 700, 700, 900, 700, 900, 3000]);
</script>

<template>
  <SceneFrame>
    <template
      v-for="(document, index) in DOCUMENTS"
      :key="document.name"
    >
      <SceneEdge
        :from="[176, document.y + 24]"
        :to="[238, 150]"
        :light="step === index + 1 ? 'forward' : null"
        on
      />
      <SceneFile
        :x="16"
        :y="document.y"
        :width="160"
        :name="document.name"
        :type="document.type"
        :color="document.color"
      />
    </template>
    <SceneEdge
      :from="[416, 87]"
      :to="[362, 150]"
      :light="step === SEARCHING ? 'forward' : null"
      :on="step >= ASKED"
    />
    <SceneEdge
      :from="[362, 150]"
      :to="[416, 205]"
      :light="step === ANSWERED ? 'forward' : null"
      :on="step >= ANSWERED"
    />

    <rect
      class="scene-surface"
      x="238"
      y="88"
      width="124"
      height="124"
      rx="24"
    />
    <circle
      v-for="(passage, index) in PASSAGES"
      :key="index"
      class="passage"
      :class="{
        'is-on': step >= passage.document + 2,
        'is-dimmed': step >= FOUND && !MATCHES.has(index),
        'is-match': step >= FOUND && MATCHES.has(index),
      }"
      :style="{ '--tone': `var(--${DOCUMENTS[passage.document].color})`, '--delay': passage.delay }"
      :cx="passage.x"
      :cy="passage.y"
      r="4.5"
    />
    <text
      class="scene-muted"
      x="300"
      y="233"
      text-anchor="middle"
    >
      Knowledge base
    </text>

    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ASKED }"
    >
      <SceneBubble
        :x="416"
        :y="69"
        :width="168"
        :lines="['Can I get a refund?']"
        mine
      />
    </g>
    <g
      class="scene-pop"
      :class="{ 'is-on': step >= ANSWERED }"
    >
      <SceneBubble
        :x="416"
        :y="178"
        :width="168"
        :lines="['Yes, within 14 days', 'Source: Refunds.pdf']"
      />
    </g>
  </SceneFrame>
</template>

<style scoped>
.passage {
  fill: hsl(var(--tone));
  opacity: 0;
  transform: scale(0);
  transform-box: fill-box;
  transform-origin: center;
}

.passage.is-on {
  opacity: 1;
  transform: none;
  transition:
    opacity 0.3s ease var(--delay),
    transform 0.4s cubic-bezier(0.34, 1.4, 0.64, 1) var(--delay);
}

.passage.is-dimmed {
  opacity: 0.18;
  transition: opacity 0.3s ease;
}

.passage.is-match {
  transform: scale(1.5);
  transition: transform 0.4s cubic-bezier(0.34, 1.6, 0.64, 1);
}
</style>
