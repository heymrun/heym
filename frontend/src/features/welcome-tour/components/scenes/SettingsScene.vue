<script setup lang="ts">
import { computed, type Component } from "vue";
import { Building2, ShieldCheck, Sparkles, UserRound, Volume2 } from "lucide-vue-next";

import SceneCheck from "@/features/welcome-tour/components/scenes/SceneCheck.vue";
import SceneFrame from "@/features/welcome-tour/components/scenes/SceneFrame.vue";
import ScenePill from "@/features/welcome-tour/components/scenes/ScenePill.vue";
import { useSceneSteps } from "@/features/welcome-tour/useSceneSteps";
import { useTypedText } from "@/features/welcome-tour/useTypedText";

const SECTIONS: { label: string; icon: Component; title: string }[] = [
  { label: "Profile", icon: UserRound, title: "Rules for Chat and the AI Assistant" },
  { label: "AI Defaults", icon: Sparkles, title: "Your default AI model" },
  { label: "Voice", icon: Volume2, title: "The voice that reads answers to you" },
  { label: "Security", icon: ShieldCheck, title: "Keep your account safe" },
  { label: "SSO", icon: Building2, title: "One sign-in for the whole team" },
];
const PROFILE = 0;
const AI_DEFAULTS = 1;
const VOICE = 2;
const SECURITY = 3;

const RULE = "Keep answers short and friendly.";
const MODELS = ["GPT", "Claude", "Gemini"];
const PROTECTIONS = ["Strong password", "Two-factor sign-in"];
const WAVE = [14, 26, 40, 22, 52, 34, 60, 30, 48, 20, 56, 38, 24, 46, 30, 18, 36, 22, 12];

// The rule is typed first; then each section stays open for a moment.
const step = useSceneSteps([400, 2600, 2100, 2100, 1900, 2600]);
const section = computed(() => Math.max(step.value - 1, 0));
const rule = useTypedText(step, 1, RULE, 1400);
</script>

<template>
  <SceneFrame>
    <rect
      class="scene-surface"
      x="40"
      y="20"
      width="520"
      height="260"
      rx="16"
    />
    <path
      class="scene-divider"
      d="M200 20 V280"
    />
    <rect
      class="nav__mark"
      :style="{ transform: `translateY(${section * 44}px)` }"
      x="52"
      y="40"
      width="136"
      height="36"
      rx="10"
    />
    <g
      v-for="(item, index) in SECTIONS"
      :key="item.label"
      class="nav"
      :class="{ 'is-current': index === section }"
    >
      <component
        :is="item.icon"
        x="65"
        :y="50 + index * 44"
        :size="16"
      />
      <text
        x="91"
        :y="62.5 + index * 44"
      >
        {{ item.label }}
      </text>
    </g>

    <g
      :key="section"
      class="content"
    >
      <text
        x="224"
        y="62.5"
      >
        {{ SECTIONS[section].title }}
      </text>

      <template v-if="section === PROFILE">
        <rect
          class="field"
          x="224"
          y="84"
          width="312"
          height="112"
          rx="12"
        />
        <text
          x="240"
          y="111"
        >
          {{ rule }}
        </text>
      </template>

      <template v-else-if="section === AI_DEFAULTS">
        <g
          v-for="(model, index) in MODELS"
          :key="model"
        >
          <rect
            class="field"
            :class="{ 'is-chosen': index === 1 }"
            x="224"
            :y="84 + index * 50"
            width="312"
            height="40"
            rx="12"
          />
          <text
            x="242"
            :y="108.5 + index * 50"
          >
            {{ model }}
          </text>
          <SceneCheck
            v-if="index === 1"
            class="chosen"
            :cx="516"
            :cy="104 + index * 50"
          />
        </g>
      </template>

      <template v-else-if="section === VOICE">
        <rect
          class="field"
          x="224"
          y="84"
          width="312"
          height="112"
          rx="12"
        />
        <rect
          v-for="(height, index) in WAVE"
          :key="index"
          class="wave"
          :style="{ '--delay': `${index * -0.13}s` }"
          :x="246 + index * 14.5"
          :y="140 - height / 2"
          width="7"
          :height="height"
          rx="3.5"
        />
      </template>

      <template v-else-if="section === SECURITY">
        <g
          v-for="(protection, index) in PROTECTIONS"
          :key="protection"
        >
          <rect
            class="field"
            x="224"
            :y="84 + index * 60"
            width="312"
            height="48"
            rx="12"
          />
          <text
            x="242"
            :y="112.5 + index * 60"
          >
            {{ protection }}
          </text>
          <SceneCheck
            class="chosen"
            :cx="514"
            :cy="108 + index * 60"
          />
        </g>
      </template>

      <template v-else>
        <rect
          class="sso"
          x="224"
          y="84"
          width="312"
          height="48"
          rx="12"
        />
        <Building2
          class="sso__icon"
          x="258"
          y="100"
          :size="16"
        />
        <text
          class="sso__text"
          x="284"
          y="112.5"
        >
          Sign in with your company account
        </text>
        <ScenePill
          class="chosen"
          :x="224"
          :y="148"
          :width="96"
          label="Connected"
          color="success"
          dot
        />
      </template>
    </g>
  </SceneFrame>
</template>

<style scoped>
.nav__mark {
  fill: hsl(var(--primary) / 0.12);
  transition: transform 0.4s cubic-bezier(0.22, 1, 0.36, 1);
}

.nav {
  color: hsl(var(--muted-foreground));
}

.nav.is-current {
  color: hsl(var(--primary));
}

.content {
  animation: content-in 0.35s ease-out;
}

.field {
  fill: hsl(var(--muted) / 0.5);
  stroke: hsl(var(--border));
}

.field.is-chosen {
  fill: hsl(var(--primary) / 0.1);
  stroke: hsl(var(--primary) / 0.6);
}

.wave {
  fill: hsl(var(--primary) / 0.8);
  transform-box: fill-box;
  transform-origin: center;
  animation: wave 1s ease-in-out var(--delay) infinite alternate;
}

.chosen {
  animation: content-in 0.3s ease-out 0.5s both;
}

.sso {
  fill: hsl(var(--primary));
}

.sso__icon {
  color: hsl(var(--primary-foreground));
}

.scene text.sso__text {
  fill: hsl(var(--primary-foreground));
}

@keyframes content-in {
  from {
    opacity: 0;
  }
}

@keyframes wave {
  from {
    transform: scaleY(0.45);
  }
}
</style>
