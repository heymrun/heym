<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId } from "vue";
import { ArrowLeft, ArrowRight, Plus } from "lucide-vue-next";

import Button from "@/components/ui/Button.vue";
import { useDialogStackLayer } from "@/composables/useDialogStack";
import { onDismissOverlays, pushOverlayState } from "@/composables/useOverlayBackHandler";
import { WELCOME_TOUR_SLIDES } from "@/features/welcome-tour/welcomeTourSlides";
import { cn } from "@/lib/utils";

const emit = defineEmits<{
  (e: "close"): void;
  (e: "create"): void;
  (e: "browse-templates"): void;
}>();

const slideIndex = ref(0);
const slide = computed(() => WELCOME_TOUR_SLIDES[slideIndex.value]);
const isLastSlide = computed(() => slideIndex.value === WELCOME_TOUR_SLIDES.length - 1);

const titleId = useId();
const panelRef = ref<HTMLElement | null>(null);
const zIndex = useDialogStackLayer(() => true);
let focusedBefore: Element | null = null;
let stopListening: (() => void) | null = null;

function goTo(index: number): void {
  slideIndex.value = Math.min(Math.max(index, 0), WELCOME_TOUR_SLIDES.length - 1);
}

function goNext(): void {
  if (isLastSlide.value) emit("create");
  else goTo(slideIndex.value + 1);
}

/** Keeps Tab inside the tour while it covers the page. */
function trapFocus(event: KeyboardEvent): void {
  const buttons = [...(panelRef.value?.querySelectorAll("button") ?? [])];
  const edge = event.shiftKey ? buttons[0] : buttons[buttons.length - 1];
  const active = document.activeElement;
  if (active !== edge && active !== panelRef.value && panelRef.value?.contains(active)) return;

  event.preventDefault();
  (event.shiftKey ? buttons[buttons.length - 1] : buttons[0])?.focus();
}

function handleKeydown(event: KeyboardEvent): void {
  // The page behind has shortcuts of its own.
  event.stopImmediatePropagation();
  if (event.key === "Tab") {
    trapFocus(event);
    return;
  }
  if (event.key === "Escape") emit("close");
  else if (event.key === "ArrowRight") goTo(slideIndex.value + 1);
  else if (event.key === "ArrowLeft") goTo(slideIndex.value - 1);
  else return;

  event.preventDefault();
}

onMounted(() => {
  focusedBefore = document.activeElement;
  panelRef.value?.focus();
  pushOverlayState();
  window.addEventListener("keydown", handleKeydown, true);
  stopListening = onDismissOverlays(() => emit("close"));
});

onUnmounted(() => {
  window.removeEventListener("keydown", handleKeydown, true);
  stopListening?.();
  if (focusedBefore instanceof HTMLElement) focusedBefore.focus();
});
</script>

<template>
  <div
    class="fixed inset-0 flex items-center justify-center p-4 sm:p-6"
    :style="{ zIndex }"
  >
    <div class="tour-backdrop fixed inset-0" />
    <section
      ref="panelRef"
      class="tour-panel relative flex max-h-full w-full max-w-[760px] flex-col overflow-y-auto rounded-2xl border border-border/60 bg-card shadow-2xl outline-none"
      role="dialog"
      aria-modal="true"
      :aria-labelledby="titleId"
      tabindex="-1"
    >
      <div class="tour-stage relative shrink-0 overflow-hidden border-b border-border/60">
        <div class="tour-stage__dots absolute inset-0" />
        <div class="relative flex gap-1 px-5 pt-3 sm:px-8 sm:pt-4">
          <button
            v-for="(item, index) in WELCOME_TOUR_SLIDES"
            :key="item.title"
            type="button"
            class="group flex-1 py-1.5 focus-visible:outline-none"
            :aria-label="`Step ${index + 1}: ${item.title}`"
            :aria-current="index === slideIndex ? 'step' : undefined"
            @click="goTo(index)"
          >
            <span
              :class="cn(
                'block h-1 rounded-full transition-colors duration-300 group-focus-visible:ring-2 group-focus-visible:ring-ring group-focus-visible:ring-offset-2 group-focus-visible:ring-offset-card',
                index <= slideIndex ? 'bg-primary' : 'bg-muted-foreground/25 group-hover:bg-muted-foreground/50',
              )"
            />
          </button>
        </div>
        <div class="relative flex h-9 items-center justify-between pl-5 pr-2 sm:pl-8 sm:pr-5">
          <p class="flex items-center gap-2 text-sm font-medium">
            <component
              :is="slide.icon"
              class="h-4 w-4 text-primary dark:text-violet-300"
              aria-hidden="true"
            />
            {{ slide.place }}
          </p>
          <button
            type="button"
            class="rounded-lg px-3 py-1.5 text-sm font-medium text-muted-foreground transition-colors hover:bg-foreground/5 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            @click="emit('close')"
          >
            Skip
          </button>
        </div>
        <div class="relative mx-auto aspect-[2/1] max-h-[46dvh] w-full">
          <Transition
            name="tour-scene"
            mode="out-in"
          >
            <component
              :is="slide.scene"
              :key="slideIndex"
            />
          </Transition>
        </div>
      </div>

      <div class="px-5 pb-5 pt-6 sm:px-8 sm:pb-7 sm:pt-7">
        <!-- All texts share one grid cell, so the buttons stay in place from slide to slide. -->
        <div
          class="grid"
          aria-live="polite"
        >
          <div
            v-for="(item, index) in WELCOME_TOUR_SLIDES"
            :key="item.title"
            class="tour-text [grid-area:1/1]"
            :class="{ 'is-current': index === slideIndex }"
          >
            <h2
              :id="index === slideIndex ? titleId : undefined"
              class="text-xl font-semibold tracking-tight sm:text-2xl md:text-2xl"
            >
              {{ item.title }}
            </h2>
            <p class="mt-2 max-w-[62ch] text-balance text-sm leading-relaxed text-muted-foreground sm:text-[15px]">
              {{ item.description }}
            </p>
          </div>
        </div>

        <div class="mt-5 flex flex-wrap items-center gap-2 sm:mt-7">
          <span class="mr-auto text-sm tabular-nums text-muted-foreground">
            {{ slideIndex + 1 }} / {{ WELCOME_TOUR_SLIDES.length }}
          </span>

          <!-- On phones only Back shares the line with the counter. -->
          <div class="contents sm:flex sm:items-center sm:gap-2">
            <Button
              variant="ghost"
              :class="{ invisible: slideIndex === 0 }"
              @click="goTo(slideIndex - 1)"
            >
              <ArrowLeft class="h-4 w-4" />
              Back
            </Button>
            <Button
              v-if="isLastSlide"
              variant="outline"
              class="order-1 w-full sm:order-none sm:w-auto"
              @click="emit('browse-templates')"
            >
              Browse templates
            </Button>
            <!-- One button for all slides, so keyboard focus stays on it up to the end. -->
            <Button
              variant="gradient"
              class="w-full sm:w-auto"
              @click="goNext"
            >
              <template v-if="isLastSlide">
                <Plus class="h-4 w-4" />
                Create your first workflow
              </template>
              <template v-else>
                Next
                <ArrowRight class="h-4 w-4" />
              </template>
            </Button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.tour-backdrop {
  background-color: hsl(0 0% 0% / 0.65);
  backdrop-filter: blur(12px);
}

.tour-stage {
  background:
    radial-gradient(60% 90% at 50% 45%, hsl(var(--primary) / 0.12), transparent),
    hsl(var(--surface-sunken));
}

.tour-stage__dots {
  background-image: radial-gradient(circle at 1px 1px, hsl(var(--muted-foreground) / 0.18) 1px, transparent 0);
  background-size: 20px 20px;
  mask-image: radial-gradient(80% 100% at 50% 50%, #000 40%, transparent);
}

.tour-text {
  visibility: hidden;
  opacity: 0;
  transform: translateX(12px);
}

.tour-text.is-current {
  visibility: visible;
  opacity: 1;
  transform: none;
  transition: opacity 0.35s ease 0.08s, transform 0.35s cubic-bezier(0.22, 1, 0.36, 1) 0.08s;
}

.tour-scene-enter-active {
  transition: opacity 0.25s ease;
}

.tour-scene-leave-active {
  transition: opacity 0.12s ease;
}

.tour-scene-enter-from,
.tour-scene-leave-to {
  opacity: 0;
}

.welcome-tour-enter-active .tour-panel {
  animation: tour-panel-in 0.35s cubic-bezier(0.22, 1, 0.36, 1) both;
}

.welcome-tour-leave-active {
  transition: opacity 0.2s ease;
}

.welcome-tour-leave-to {
  opacity: 0;
}

@keyframes tour-panel-in {
  from {
    opacity: 0;
    transform: translateY(12px) scale(0.97);
  }
}

@media (prefers-reduced-motion: reduce) {
  .tour-text.is-current,
  .welcome-tour-enter-active .tour-panel {
    animation: none;
    transition: none;
  }
}
</style>
