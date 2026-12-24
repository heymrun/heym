import { computed, type ComputedRef, type Ref } from "vue";
import { useTransition } from "@vueuse/core";

/** A text that is typed during one step of a scene, letter by letter. */
export function useTypedText(
  step: Ref<number>,
  typingStep: number,
  text: string,
  duration: number,
): ComputedRef<string> {
  const length = useTransition(() => (step.value >= typingStep ? text.length : 0), {
    duration,
    disabled: computed(() => step.value !== typingStep),
  });
  return computed(() => text.slice(0, Math.round(length.value)));
}
