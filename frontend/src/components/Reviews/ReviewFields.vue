<script setup lang="ts">
import { useId } from "vue";

import type { ReviewField } from "@/types/review";
import { reviewInputClass } from "@/components/Reviews/reviewInput";

interface Props {
  fields: ReviewField[];
  disabled?: boolean;
  roomy?: boolean;
}

defineProps<Props>();

const values = defineModel<Record<string, string>>({ required: true });
const id = useId();

function fill(name: string, event: Event): void {
  const { value } = event.target as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
  values.value = { ...values.value, [name]: value };
}
</script>

<template>
  <div
    v-for="(field, index) in fields"
    :key="field.name"
    class="flex flex-col gap-1"
  >
    <label
      :for="`${id}-${index}`"
      class="font-medium"
    >{{ field.label }}<span
      v-if="!field.required"
      class="font-normal text-muted-foreground"
    > (optional)</span></label>
    <select
      v-if="field.type === 'select'"
      :id="`${id}-${index}`"
      :value="values[field.name] ?? ''"
      :class="reviewInputClass(roomy)"
      :required="field.required"
      :disabled="disabled"
      @change="fill(field.name, $event)"
    >
      <option value="" />
      <option
        v-for="option in field.options"
        :key="option"
      >
        {{ option }}
      </option>
    </select>
    <textarea
      v-else-if="field.type === 'multiline'"
      :id="`${id}-${index}`"
      :value="values[field.name]"
      rows="3"
      class="resize-y"
      :class="reviewInputClass(roomy)"
      :placeholder="field.placeholder"
      :required="field.required"
      :disabled="disabled"
      @input="fill(field.name, $event)"
    />
    <input
      v-else
      :id="`${id}-${index}`"
      :value="values[field.name]"
      :type="field.type"
      step="any"
      :class="reviewInputClass(roomy)"
      :placeholder="field.placeholder"
      :required="field.required"
      :disabled="disabled"
      @input="fill(field.name, $event)"
    >
  </div>
</template>
