<script setup lang="ts">
import { computed } from "vue";

import type {
  GoogleEndpoint,
  GoogleEndpointForm,
  GoogleLocationChoice,
} from "@/components/Credentials/googleEndpoint";

import {
  GOOGLE_ENDPOINT_OPTIONS,
  GOOGLE_LOCATION_OPTIONS,
  googleProjectIdError,
  googleRegionError,
} from "@/components/Credentials/googleEndpoint";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Select from "@/components/ui/Select.vue";

/** Where a Google credential calls Gemini: AI Studio, or a Google Cloud project. */
defineProps<{ disabled?: boolean }>();

const form = defineModel<GoogleEndpointForm>("form", { required: true });

const projectIdError = computed((): string | null => googleProjectIdError(form.value));
const regionError = computed((): string | null => googleRegionError(form.value));

function update(changes: Partial<GoogleEndpointForm>): void {
  form.value = { ...form.value, ...changes };
}
</script>

<template>
  <div class="space-y-4">
    <div class="space-y-2">
      <Label for="cred-google-endpoint">Endpoint</Label>
      <Select
        id="cred-google-endpoint"
        :model-value="form.endpoint"
        :options="GOOGLE_ENDPOINT_OPTIONS"
        :disabled="disabled"
        @update:model-value="update({ endpoint: $event as GoogleEndpoint })"
      />
      <p class="text-xs text-muted-foreground">
        <template v-if="form.endpoint === 'agent_platform'">
          Calls Gemini in your Google Cloud project, which pays for the usage.
        </template>
        <template v-else>
          Calls Gemini with an API key from Google AI Studio.
        </template>
      </p>
    </div>

    <template v-if="form.endpoint === 'agent_platform'">
      <div class="space-y-2">
        <Label for="cred-google-project">Project ID</Label>
        <Input
          id="cred-google-project"
          :model-value="form.projectId"
          placeholder="my-project-123"
          :disabled="disabled"
          @update:model-value="update({ projectId: String($event) })"
        />
        <p
          v-if="projectIdError"
          class="text-xs text-destructive"
        >
          {{ projectIdError }}
        </p>
      </div>

      <div class="space-y-2">
        <Label for="cred-google-location">Location</Label>
        <Select
          id="cred-google-location"
          :model-value="form.locationChoice"
          :options="GOOGLE_LOCATION_OPTIONS"
          :disabled="disabled"
          @update:model-value="update({ locationChoice: $event as GoogleLocationChoice })"
        />
        <Input
          v-if="form.locationChoice === 'region'"
          id="cred-google-region"
          :model-value="form.region"
          aria-label="Region"
          placeholder="europe-west4"
          :disabled="disabled"
          @update:model-value="update({ region: String($event) })"
        />
        <p
          v-if="regionError"
          class="text-xs text-destructive"
        >
          {{ regionError }}
        </p>
        <p
          v-else
          class="text-xs text-muted-foreground"
        >
          The location decides which models are offered. Gemini Helium runs in Global and United
          States.
        </p>
      </div>
    </template>
  </div>
</template>
