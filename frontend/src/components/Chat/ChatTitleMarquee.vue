<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

/**
 * A chat title on one line. While its row (the nearest `group`) is hovered, a title that does
 * not fit slides to show its end and back, in a loop; one that fits stays still. With reduced
 * motion it stays cut with an ellipsis.
 */
const props = defineProps<{ text: string }>();

const box = ref<HTMLElement | null>(null);
const line = ref<HTMLElement | null>(null);
// How far the text must move to show its last character, in pixels.
const distance = ref(0);
let observer: ResizeObserver | null = null;

function measure(): void {
  if (!box.value || !line.value) return;
  distance.value = Math.max(0, Math.ceil(line.value.scrollWidth - box.value.clientWidth));
}

// About 45 px a second, with a pause at each end.
const style = computed(() => ({
  "--chat-title-distance": `${distance.value}px`,
  "--chat-title-duration": `${Math.max(2.5, distance.value / 45 + 1.5)}s`,
}));

onMounted(() => {
  measure();
  if (typeof ResizeObserver !== "undefined" && box.value) {
    observer = new ResizeObserver(measure);
    observer.observe(box.value);
  }
});
watch(() => props.text, () => void nextTick(measure));
onBeforeUnmount(() => observer?.disconnect());
</script>

<template>
  <span
    ref="box"
    class="chat-title-marquee block min-w-0 overflow-hidden whitespace-nowrap"
    :data-overflow="distance > 0 ? '' : undefined"
    :style="style"
  >
    <span
      ref="line"
      class="chat-title-marquee-text"
    >{{ text }}</span>
  </span>
</template>

<style>
.chat-title-marquee-text {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
}
.group:hover .chat-title-marquee[data-overflow] > .chat-title-marquee-text {
  display: inline-block;
  overflow: visible;
  text-overflow: clip;
  animation: chat-title-marquee var(--chat-title-duration) ease-in-out 0.3s infinite alternate;
}
@keyframes chat-title-marquee {
  0%,
  15% {
    transform: translateX(0);
  }
  85%,
  100% {
    transform: translateX(calc(-1 * var(--chat-title-distance)));
  }
}
@media (prefers-reduced-motion: reduce) {
  .group:hover .chat-title-marquee[data-overflow] > .chat-title-marquee-text {
    display: block;
    overflow: hidden;
    text-overflow: ellipsis;
    animation: none;
  }
}
</style>
