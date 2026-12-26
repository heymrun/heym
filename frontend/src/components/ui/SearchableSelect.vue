<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  ComboboxAnchor,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxInput,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxLabel,
  ComboboxRoot,
  ComboboxTrigger,
  ComboboxViewport,
} from "radix-vue";
import { Check, ChevronDown, Search, X } from "lucide-vue-next";

import { cn } from "@/lib/utils";

interface Option {
  value: string | undefined;
  label: string;
  /** Short tag shown beside the label, such as a type; search matches it too. */
  hint?: string;
  /** Listed but not selectable. */
  disabled?: boolean;
}

interface InternalOption extends Option {
  key: string;
}

interface OptionGroup {
  label?: string;
  options: Option[];
}

interface InternalOptionGroup {
  key: string;
  label?: string;
  options: InternalOption[];
}

interface Props {
  id?: string;
  modelValue?: string | undefined;
  options?: Option[];
  groups?: OptionGroup[];
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  disabled?: boolean;
  clearable?: boolean;
  clearAriaLabel?: string;
  /** Offers the typed text itself as a value when no option has it. */
  allowCustom?: boolean;
  /** Hides the leading search icon while closed, for compact inline triggers. */
  hideTriggerIcon?: boolean;
  class?: string;
  selectClass?: string;
  contentClass?: string;
}

const props = withDefaults(defineProps<Props>(), {
  id: undefined,
  modelValue: "",
  options: () => [],
  groups: undefined,
  placeholder: "Select...",
  searchPlaceholder: "Search...",
  emptyText: "No results found.",
  disabled: false,
  clearable: false,
  clearAriaLabel: "Clear selection",
  allowCustom: false,
  hideTriggerIcon: false,
  class: undefined,
  selectClass: undefined,
  contentClass: undefined,
});

const emit = defineEmits<{
  (e: "update:modelValue", value: string | undefined): void;
}>();

const open = ref(false);
const searchTerm = ref("");
const selectedKey = ref<string>("");

const CUSTOM_KEY = "custom-value";

const optionGroups = computed<InternalOptionGroup[]>(() => {
  const groups = props.groups && props.groups.length > 0
    ? props.groups
    : [{ options: props.options }];

  const listed = groups.map((group, groupIndex) => ({
    key: `group-${groupIndex}`,
    label: group.label,
    options: group.options.map((option, optionIndex) => ({
      ...option,
      key: `group-${groupIndex}-option-${optionIndex}`,
    })),
  })).filter((group) => group.options.length > 0);

  const typed = searchTerm.value.trim();
  const isListed = listed.some((group) =>
    group.options.some((option) => option.value === typed || option.label === typed)
  );
  if (!props.allowCustom || !open.value || !typed || isListed) return listed;
  const custom = { key: CUSTOM_KEY, value: typed, label: `Use "${typed}"` };
  return [...listed, { key: "group-custom", options: [custom] }];
});

const internalOptions = computed<InternalOption[]>(() =>
  optionGroups.value.flatMap((group) => group.options)
);

const selectedOption = computed<InternalOption | undefined>(() => {
  return internalOptions.value.find((option) => {
    const value = option.value ?? "";
    return value === (props.modelValue ?? "");
  });
});

const hasValue = computed<boolean>(() => {
  return typeof props.modelValue === "string" && props.modelValue.length > 0;
});

const triggerSizingText = computed<string>(() => {
  return selectedOption.value?.label ?? props.placeholder;
});

/** The search icon always returns while open, where the trigger acts as a search field. */
const showTriggerIcon = computed<boolean>(() => !props.hideTriggerIcon || open.value);

/**
 * The sizing span reserves the space the label cannot use. Without the icon the
 * trigger still spends 16px on input padding plus 36px on the chevron, so a
 * pl-3 reservation left the last characters clipped.
 */
const sizingSpanPadStart = computed<string>(() => (showTriggerIcon.value ? "pl-12" : "pl-6"));

const inputClass = computed(() =>
  cn(
    "h-full w-0 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground/60 disabled:cursor-not-allowed",
    showTriggerIcon.value ? "px-2" : "pl-3 pr-1"
  )
);

const wrapperClass = computed(() =>
  cn("relative group min-w-0 w-full", props.class)
);

const anchorClass = computed(() =>
  cn(
    "flex h-11 min-h-[44px] md:h-10 w-full items-center rounded-xl border border-border bg-background text-sm",
    "focus-within:outline-none focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/15",
    "disabled:cursor-not-allowed disabled:opacity-50 disabled:bg-muted/50",
    "transition-all duration-200 shadow-sm hover:border-border/80",
    props.disabled && "cursor-not-allowed opacity-50 bg-muted/50",
    props.selectClass
  )
);

// A narrow field still opens a menu up to 32rem, so a long option stays readable.
// A wider field keeps the menu at its own width; rows fill that, with no empty strip.
const contentStyle: Record<string, string> = {
  minWidth: "var(--radix-combobox-trigger-width)",
  maxWidth: "max(var(--radix-combobox-trigger-width), min(32rem, calc(100vw - 1rem)))",
};

const contentClass = computed(() =>
  cn(
    "z-50 mt-1 max-h-72 w-max overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-lg",
    "data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0",
    props.contentClass
  )
);

watch(
  [selectedOption, internalOptions],
  () => {
    selectedKey.value = selectedOption.value?.key ?? "";
    if (!open.value) {
      searchTerm.value = selectedOption.value?.label ?? "";
    }
  },
  { immediate: true }
);

watch(open, (isOpen) => {
  if (isOpen) {
    searchTerm.value = "";
    return;
  }

  searchTerm.value = selectedOption.value?.label ?? "";
});

function displayValue(key: string): string {
  const option = internalOptions.value.find((item) => item.key === key);
  return option?.label ?? "";
}

function filterOptions(keys: string[], term: string): string[] {
  const normalizedTerm = term.trim().toLowerCase();
  if (!normalizedTerm) {
    return keys;
  }

  return keys.filter((key) => {
    const option = internalOptions.value.find((item) => item.key === key);
    if (!option) {
      return false;
    }
    if (key === CUSTOM_KEY) {
      return true;
    }

    return [option.label, option.value ?? "", option.hint ?? ""].some((text) =>
      text.toLowerCase().includes(normalizedTerm)
    );
  });
}

function openOptions(): void {
  if (!props.disabled) {
    open.value = true;
  }
}

function handleUpdateSelectedKey(key: string | undefined): void {
  const nextKey = key ?? "";
  const option = internalOptions.value.find((item) => item.key === nextKey);
  if (!option && selectedOption.value) {
    selectedKey.value = selectedOption.value.key;
    searchTerm.value = selectedOption.value.label;
    return;
  }

  selectedKey.value = nextKey;
  searchTerm.value = option?.label ?? "";
  const value = option?.value;
  emit("update:modelValue", value && value.length > 0 ? value : undefined);
}

function handleItemSelect(event: Event, option: InternalOption): void {
  if ((option.value ?? "") !== (props.modelValue ?? "")) {
    return;
  }

  event.preventDefault();
  selectedKey.value = option.key;
  searchTerm.value = option.label;
  open.value = false;
}

function clearValue(): void {
  selectedKey.value = "";
  searchTerm.value = "";
  emit("update:modelValue", undefined);
}
</script>

<template>
  <ComboboxRoot
    v-model="selectedKey"
    v-model:open="open"
    v-model:search-term="searchTerm"
    :disabled="disabled"
    :display-value="displayValue"
    :filter-function="filterOptions"
    :reset-search-term-on-blur="true"
    class="relative w-full"
    @update:model-value="handleUpdateSelectedKey"
  >
    <ComboboxAnchor :class="wrapperClass">
      <span
        aria-hidden="true"
        class="invisible block h-0 overflow-hidden whitespace-nowrap text-sm"
        :class="['pr-9', sizingSpanPadStart]"
      >
        {{ triggerSizingText }}
      </span>
      <div
        :class="anchorClass"
        @click="openOptions"
      >
        <Search
          v-if="showTriggerIcon"
          class="ml-3.5 h-4 w-4 shrink-0 text-muted-foreground"
        />
        <ComboboxInput
          :id="id"
          :class="inputClass"
          :placeholder="open ? searchPlaceholder : placeholder"
          :disabled="disabled"
        />
        <!-- The clear button takes the chevron's place on hover instead of sitting beside it. -->
        <span class="relative mr-2 flex h-7 w-7 shrink-0">
          <ComboboxTrigger
            class="flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-all hover:bg-muted hover:text-foreground disabled:cursor-not-allowed"
            :class="clearable && hasValue && !disabled ? 'group-hover:opacity-0 group-hover:pointer-events-none group-focus-within:opacity-0 group-focus-within:pointer-events-none' : ''"
            :disabled="disabled"
            aria-label="Toggle options"
          >
            <ChevronDown class="h-4 w-4" />
          </ComboboxTrigger>
          <button
            v-if="clearable && hasValue && !disabled"
            type="button"
            :aria-label="clearAriaLabel"
            class="absolute inset-0 flex items-center justify-center rounded-md text-muted-foreground opacity-0 pointer-events-none transition-all hover:bg-muted hover:text-foreground group-hover:opacity-100 group-hover:pointer-events-auto group-focus-within:opacity-100 group-focus-within:pointer-events-auto"
            @mousedown.prevent.stop
            @click.prevent.stop="clearValue"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </span>
      </div>
    </ComboboxAnchor>

    <Teleport to="body">
      <ComboboxContent
        position="popper"
        side="bottom"
        align="start"
        :side-offset="4"
        :class="contentClass"
        :style="contentStyle"
      >
        <ComboboxViewport class="max-h-72 overflow-y-auto p-1">
          <ComboboxEmpty class="px-3 py-6 text-center text-sm text-muted-foreground">
            {{ emptyText }}
          </ComboboxEmpty>
          <ComboboxGroup
            v-for="group in optionGroups"
            :key="group.key"
            class="py-1"
          >
            <ComboboxLabel
              v-if="group.label"
              class="mb-1 mt-2 rounded-md bg-muted/70 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground first:mt-0"
            >
              {{ group.label }}
            </ComboboxLabel>
            <ComboboxItem
              v-for="option in group.options"
              :key="option.key"
              :value="option.key"
              :disabled="option.disabled"
              class="relative flex min-h-9 w-full cursor-pointer select-none items-center rounded-lg py-2 pl-8 pr-3 text-sm outline-none transition-colors data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50"
              @select="handleItemSelect($event, option)"
            >
              <ComboboxItemIndicator class="absolute left-2 flex h-4 w-4 items-center justify-center">
                <Check class="h-4 w-4" />
              </ComboboxItemIndicator>
              <span class="min-w-0 whitespace-normal break-words">{{ option.label }}</span>
              <span
                v-if="option.hint"
                class="ml-auto shrink-0 pl-3"
              >
                <span class="rounded-md bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
                  {{ option.hint }}
                </span>
              </span>
            </ComboboxItem>
          </ComboboxGroup>
        </ComboboxViewport>
      </ComboboxContent>
    </Teleport>
  </ComboboxRoot>
</template>
