import type { ComputedRef, Ref } from "vue";
import { TransitionPresets, useTransition } from "@vueuse/core";

import type { Point } from "@/features/welcome-tour/scenePaths";
import { prefersReducedMotion } from "@/features/welcome-tour/useSceneSteps";

/** Glides from one point to the next as the scene moves on. */
export function useSceneCursor(
  step: Ref<number>,
  pointAt: (step: number) => Point,
  duration: number,
): ComputedRef<number[]> {
  return useTransition(() => [...pointAt(step.value)], {
    duration,
    transition: TransitionPresets.easeInOutCubic,
    disabled: prefersReducedMotion(),
  });
}
