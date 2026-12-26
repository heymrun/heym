<script setup lang="ts">
import { computed, toRef } from "vue";

import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import {
  addSlackChannel,
  isSlackChannelId,
  parseSlackChannels,
  readSlackChannels,
} from "@/lib/slackMentionChannels";
import { useSlackChannels } from "./useSlackChannels";

const props = defineProps<{
  modelValue: string;
  /** Empty when the credential has no bot token to list channels with. */
  botCredentialId: string;
}>();

const emit = defineEmits<{
  (e: "update:modelValue", value: string): void;
}>();

const { channels, loading, error } = useSlackChannels(toRef(props, "botCredentialId"));

const selected = computed(() => readSlackChannels(props.modelValue, channels.value));
const options = computed(() =>
  channels.value
    .filter((channel) => !selected.value.known.includes(channel))
    .map((channel) => ({
      value: channel.id,
      label: `#${channel.name}`,
      hint: channel.is_member ? undefined : "bot not in channel",
    })),
);
const names = computed((): string => selected.value.known.map((channel) => `#${channel.name}`).join(", "));
const warning = computed((): string => {
  if (!props.botCredentialId) {
    const byName = parseSlackChannels(props.modelValue).filter((entry) => !isSlackChannelId(entry));
    return byName.length ? `Channel names need a Slack Bot credential. Use the channel ID for ${byName.join(", ")}.` : "";
  }
  if (!channels.value.length || !selected.value.unknown.length) return "";
  return `Not found in this workspace: ${selected.value.unknown.join(", ")}`;
});

function add(id: string | undefined): void {
  const channel = channels.value.find((item) => item.id === id);
  if (channel) emit("update:modelValue", addSlackChannel(props.modelValue, channel));
}
</script>

<template>
  <div
    class="space-y-2"
    data-testid="slack-mention-channels"
  >
    <Label for="slack-mention-channels">Channels (optional)</Label>
    <Input
      id="slack-mention-channels"
      :model-value="modelValue"
      placeholder="#support, C0123ABCD"
      @update:model-value="emit('update:modelValue', $event)"
    />
    <SearchableSelect
      v-if="botCredentialId && !error"
      :model-value="''"
      :options="options"
      :placeholder="loading ? 'Loading channels...' : 'Add a channel...'"
      search-placeholder="Search channels..."
      @update:model-value="add"
    />
    <p
      v-if="error || warning"
      class="text-xs text-amber-500"
    >
      {{ error || warning }}
    </p>
    <p class="text-xs text-muted-foreground">
      <template v-if="names">
        Only mentions in {{ names }} start a run.
      </template>
      <template v-else>
        Comma separated. Only mentions in these channels start a run; empty means every channel the bot is in.
      </template>
    </p>
  </div>
</template>
