import { ref, watch } from "vue";
import type { Ref } from "vue";
import axios from "axios";

import type { SlackChannel } from "@/types/slack";
import { slackApi } from "@/services/api";

export interface SlackChannels {
  channels: Ref<SlackChannel[]>;
  loading: Ref<boolean>;
  error: Ref<string>;
}

function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail;
    if (typeof detail === "string" && detail) return detail;
  }
  return "Could not read this workspace's channels";
}

/** The channels a Slack Bot credential can see; an empty id loads nothing. */
export function useSlackChannels(botCredentialId: Ref<string>): SlackChannels {
  const channels = ref<SlackChannel[]>([]);
  const loading = ref(false);
  const error = ref("");

  watch(
    botCredentialId,
    async (id) => {
      channels.value = [];
      error.value = "";
      loading.value = Boolean(id);
      if (!id) return;
      try {
        const found = await slackApi.listChannels(id);
        if (botCredentialId.value === id) channels.value = found;
      } catch (caught: unknown) {
        if (botCredentialId.value === id) error.value = errorMessage(caught);
      } finally {
        if (botCredentialId.value === id) loading.value = false;
      }
    },
    { immediate: true },
  );

  return { channels, loading, error };
}
