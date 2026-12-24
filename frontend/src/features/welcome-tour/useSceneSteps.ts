import { onScopeDispose, ref, type Ref } from "vue";

export function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Walks through the steps of a scene and starts over from `loopFrom`; each step stays for its own time.
 * With reduced motion the scene stands still on its last step, the finished picture.
 */
export function useSceneSteps(durations: readonly number[], loopFrom = 0): Ref<number> {
  if (prefersReducedMotion()) return ref(durations.length - 1);

  const step = ref(0);
  let timer = 0;

  function waitForNext(): void {
    timer = window.setTimeout(() => {
      step.value = step.value + 1 < durations.length ? step.value + 1 : loopFrom;
      waitForNext();
    }, durations[step.value]);
  }

  waitForNext();
  onScopeDispose(() => window.clearTimeout(timer));
  return step;
}
