import { readonly, ref, type DeepReadonly, type Ref } from "vue";

import { hasOpenDialog } from "@/composables/useDialogStack";
import { checkNewcomer } from "@/features/welcome-tour/firstWorkflow";
import { useAuthStore } from "@/stores/auth";
import type { WorkflowListItem } from "@/types/workflow";

export interface UseWelcomeTourResult {
  /** As of the last time the home page opened; null until its workflow list has arrived. */
  isNewcomer: DeepReadonly<Ref<boolean | null>>;
  isTourOpen: DeepReadonly<Ref<boolean>>;
  greetNewcomer: (workflows: readonly WorkflowListItem[]) => void;
  closeTour: () => void;
}

/** Shows newcomers what Heym does, each time they open the home page, until they create a workflow. */
export function useWelcomeTour(): UseWelcomeTourResult {
  const authStore = useAuthStore();
  const isNewcomer = ref<boolean | null>(null);
  const isTourOpen = ref(false);

  function greetNewcomer(workflows: readonly WorkflowListItem[]): void {
    if (!authStore.user) return;
    isNewcomer.value = checkNewcomer(authStore.user.id, workflows);
    if (isNewcomer.value && !hasOpenDialog()) isTourOpen.value = true;
  }

  function closeTour(): void {
    isTourOpen.value = false;
  }

  return {
    isNewcomer: readonly(isNewcomer),
    isTourOpen: readonly(isTourOpen),
    greetNewcomer,
    closeTour,
  };
}
