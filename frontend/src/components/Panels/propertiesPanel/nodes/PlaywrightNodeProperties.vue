<script setup lang="ts">
import { ChevronDown, ChevronRight, MousePointerClick, Plus, Power, Trash2 } from "lucide-vue-next";
import Button from "@/components/ui/Button.vue";
import ExpressionInput from "@/components/ui/ExpressionInput.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import Select from "@/components/ui/Select.vue";
import Textarea from "@/components/ui/Textarea.vue";
import type { PlaywrightStepAction } from "@/types/workflow";
import { usePropertiesPanelContext } from "../usePropertiesPanelController";
import {
  PLAYWRIGHT_AI_STEP_TIMEOUT_MAX_MS,
  PLAYWRIGHT_AI_STEP_TIMEOUT_MIN_MS,
  PLAYWRIGHT_AUTH_CHECK_TIMEOUT_MIN_MS,
  PLAYWRIGHT_TIMEOUT_MAX_MS,
  PLAYWRIGHT_TIMEOUT_MIN_MS,
  usePlaywrightWholeNumberFields,
} from "./usePlaywrightWholeNumberFields";

const {
  workflowStore,
  expandedSavedStepKey,
  openSelectorPickerPlaywright,
  selectedNode,
  selectedNodeEvaluateDialogLabel,
  credentialOptions,
  playwrightMode,
  playwrightModeOptions,
  setPlaywrightMode,
  playwrightStepActionOptions,
  loadPlaywrightAiStepModels,
  playwrightAiStepModelOptions,
  playwrightStepSections,
  getPlaywrightSteps,
  savedStepKey,
  addPlaywrightStep,
  duplicatePlaywrightStep,
  removePlaywrightStep,
  movePlaywrightStepUp,
  movePlaywrightStepDown,
  playwrightStepDialogKey,
  playwrightStepActionLabel,
  playwrightExpressionNavPlan,
  playwrightExprNavGlobalIndexForAuthState,
  playwrightExprNavGlobalIndexForAuthSelector,
  playwrightExprNavGlobalIndexForStep,
  bindPlaywrightExprSlotRef,
  handlePlaywrightExpressionFieldNavigate,
  onPlaywrightRegisterExpressionFieldIndex,
  updatePlaywrightStep,
  updatePlaywrightStepSavedStep,
  removePlaywrightStepSavedStep,
  formatSavedStep,
  updateNodeData,
} = usePropertiesPanelContext();

const {
  authCheckTimeoutDraft,
  authCheckTimeoutError,
  handleAuthCheckTimeoutInput,
  handleAuthCheckTimeoutBlur,
  handleAuthCheckTimeoutFocus,
  playwrightTimeoutDraft,
  playwrightTimeoutError,
  handlePlaywrightTimeoutInput,
  handlePlaywrightTimeoutBlur,
  handlePlaywrightTimeoutFocus,
  getAiStepTimeoutDraft,
  getAiStepTimeoutError,
  handleAiStepTimeoutInput,
  handleAiStepTimeoutBlur,
  handleAiStepTimeoutFocus,
  moveStepUp,
  moveStepDown,
  removeStep,
} = usePlaywrightWholeNumberFields({
  selectedNode,
  updateNodeData,
  updatePlaywrightStep,
  movePlaywrightStepUp,
  movePlaywrightStepDown,
  removePlaywrightStep,
});

const PLAYWRIGHT_CODE_PLACEHOLDER = `from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
    browser = p.chromium.launch(headless=headless, args=["--no-sandbox"])
    page = browser.new_page()
    page.set_default_timeout(timeout_ms)
    page.goto("https://example.com")
    title = page.title()
    browser.close()
    print(json.dumps({"status": "ok", "results": {"title": title}}))`;
</script>

<template>
  <template v-if="selectedNode">
    <div class="space-y-4">
      <div
        class="space-y-2"
        data-testid="playwright-mode-field"
      >
        <Label>Mode</Label>
        <Select
          :model-value="playwrightMode"
          :options="playwrightModeOptions"
          @update:model-value="setPlaywrightMode(($event as 'steps' | 'code'))"
        />
        <p class="text-xs text-muted-foreground">
          Steps builds browser actions visually. Run Code executes custom Playwright Python in the
          hardened sandbox (requires
          <code class="font-mono">HEYM_PLAYWRIGHT_CUSTOM_CODE_ENABLED=true</code>).
        </p>
      </div>

      <template v-if="playwrightMode === 'code'">
        <div
          class="space-y-2"
          data-testid="playwright-code-field"
        >
          <Label>Playwright code</Label>
          <Textarea
            :model-value="selectedNode.data.playwrightCode || ''"
            :placeholder="PLAYWRIGHT_CODE_PLACEHOLDER"
            :rows="16"
            wrap="off"
            class="font-mono text-xs leading-relaxed"
            @update:model-value="updateNodeData('playwrightCode', $event)"
          />
          <p class="text-xs text-muted-foreground">
            Available in the wrapper:
            <code class="font-mono">inputs</code>,
            <code class="font-mono">headless</code>,
            <code class="font-mono">timeout_ms</code>,
            <code class="font-mono">capture_network</code>.
            Use
            <code class="font-mono">$nodeLabel.field</code>
            expressions in the code; print a JSON object with
            <code class="font-mono">status</code>
            and
            <code class="font-mono">results</code>.
            In the sandbox, launch Chromium with
            <code class="font-mono">args=["--no-sandbox"]</code>.
          </p>
        </div>
      </template>

      <template v-else>
        <div class="space-y-2">
          <Label class="text-muted-foreground">Auth & Session</Label>
          <div class="flex items-center gap-2">
            <input
              id="playwright-auth-enabled"
              type="checkbox"
              class="h-4 w-4 rounded border-input bg-background"
              :checked="selectedNode.data.playwrightAuthEnabled === true"
              @change="updateNodeData('playwrightAuthEnabled', ($event.target as HTMLInputElement).checked)"
            >
            <Label
              for="playwright-auth-enabled"
              class="text-sm font-normal"
            >
              Restore session from cookies/storageState
            </Label>
          </div>
          <p class="text-xs text-muted-foreground">
            Load session data from an expression like <code class="font-mono">$global.authState</code>, verify
            login with a selector, and run fallback login steps only when needed.
          </p>

          <div
            v-if="selectedNode.data.playwrightAuthEnabled"
            class="space-y-3 rounded-md border border-border/60 bg-muted/20 p-3"
          >
            <div class="space-y-1">
              <Label class="text-xs">Auth state expression</Label>
              <ExpressionInput
                :ref="(el) => bindPlaywrightExprSlotRef('authState', el)"
                :model-value="selectedNode.data.playwrightAuthStateExpression || ''"
                placeholder="$global.authState or [{&quot;name&quot;:&quot;session&quot;,...}]"
                :rows="2"
                :nodes="workflowStore.nodes"
                :node-results="workflowStore.nodeResults"
                :edges="workflowStore.edges"
                :current-node-id="selectedNode.id"
                :dialog-node-label="selectedNodeEvaluateDialogLabel"
                dialog-key-label="Playwright auth · state expression"
                :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                :navigation-index="playwrightExprNavGlobalIndexForAuthState()"
                :navigation-total="playwrightExpressionNavPlan.total"
                @navigate="handlePlaywrightExpressionFieldNavigate"
                @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                @update:model-value="updateNodeData('playwrightAuthStateExpression', $event)"
              />
              <p class="text-xs text-muted-foreground">
                Accepts a Playwright <code class="font-mono">storageState</code> object or a raw
                <code class="font-mono">cookies[]</code> array, including JSON strings of either.
              </p>
            </div>

            <div class="space-y-1">
              <Label class="text-xs">Authenticated selector</Label>
              <ExpressionInput
                :ref="(el) => bindPlaywrightExprSlotRef('authSelector', el)"
                :model-value="selectedNode.data.playwrightAuthCheckSelector || ''"
                placeholder="nav [data-user-menu] or text=Dashboard"
                :rows="1"
                :nodes="workflowStore.nodes"
                :node-results="workflowStore.nodeResults"
                :edges="workflowStore.edges"
                :current-node-id="selectedNode.id"
                :dialog-node-label="selectedNodeEvaluateDialogLabel"
                dialog-key-label="Playwright auth · check selector"
                :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                :navigation-index="playwrightExprNavGlobalIndexForAuthSelector()"
                :navigation-total="playwrightExpressionNavPlan.total"
                @navigate="handlePlaywrightExpressionFieldNavigate"
                @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                @update:model-value="updateNodeData('playwrightAuthCheckSelector', $event)"
              />
              <p class="text-xs text-muted-foreground">
                The selector must be visible after the first navigate step. If not, fallback login steps run.
              </p>
            </div>

            <div class="space-y-1">
              <Label
                for="playwright-auth-check-timeout"
                class="text-xs"
              >Auth check timeout (ms)</Label>
              <Input
                id="playwright-auth-check-timeout"
                type="number"
                :model-value="authCheckTimeoutDraft"
                placeholder="5000"
                :min="PLAYWRIGHT_AUTH_CHECK_TIMEOUT_MIN_MS"
                :error="Boolean(authCheckTimeoutError)"
                @focus="handleAuthCheckTimeoutFocus"
                @update:model-value="handleAuthCheckTimeoutInput($event)"
                @blur="handleAuthCheckTimeoutBlur"
              />
              <p
                v-if="authCheckTimeoutError"
                class="text-xs text-destructive"
              >
                {{ authCheckTimeoutError }}
              </p>
            </div>
          </div>
        </div>

        <div
          v-for="section in playwrightStepSections"
          :key="section.key"
          class="space-y-2"
        >
          <div class="flex items-center justify-between gap-3">
            <div class="space-y-0.5">
              <Label>{{ section.label }}</Label>
              <p
                v-if="section.helpText"
                class="text-xs text-muted-foreground"
              >
                {{ section.helpText }}
              </p>
            </div>
            <Button
              variant="outline"
              size="sm"
              class="h-7 text-xs"
              @click="addPlaywrightStep(section.key)"
            >
              <Plus class="h-3 w-3 mr-1" />
              Add Step
            </Button>
          </div>

          <div
            v-for="(step, index) in getPlaywrightSteps(section.key)"
            :key="`${section.key}-${index}`"
            :data-playwright-step="section.key"
            class="space-y-2 p-3 border rounded-md bg-muted/30"
            :class="step.disabled === true && 'border-dashed opacity-60'"
          >
            <div class="flex items-center justify-between gap-2">
              <span
                class="text-xs font-medium shrink-0 whitespace-nowrap"
                :class="step.disabled === true && 'line-through text-muted-foreground/70'"
              >
                Step {{ index + 1 }}
              </span>
              <div class="flex items-center gap-1 shrink-0">
                <Button
                  variant="outline"
                  size="sm"
                  class="!h-7 !min-h-0 !w-7 !p-0 shrink-0"
                  :class="step.disabled === true
                    ? 'text-muted-foreground/40 hover:text-muted-foreground'
                    : 'text-muted-foreground hover:text-foreground'"
                  :aria-label="step.disabled === true ? 'Enable step' : 'Disable step'"
                  :aria-pressed="step.disabled !== true"
                  :title="step.disabled === true ? 'Step is skipped — click to enable' : 'Step runs — click to skip it'"
                  :data-testid="`playwright-step-toggle-${section.key}-${index}`"
                  @click="updatePlaywrightStep(section.key, index, 'disabled', step.disabled !== true)"
                >
                  <Power class="h-3.5 w-3.5 shrink-0" />
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  class="!h-7 !min-h-0 !w-7 !p-0 shrink-0 text-muted-foreground hover:text-foreground"
                  aria-label="Copy step"
                  title="Copy step to the end"
                  @click="duplicatePlaywrightStep(section.key, index)"
                >
                  <svg
                    class="h-3.5 w-3.5 shrink-0"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="2"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    aria-hidden="true"
                  >
                    <rect
                      x="8"
                      y="8"
                      width="14"
                      height="14"
                      rx="2"
                      ry="2"
                    />
                    <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
                  </svg>
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  class="!h-7 !min-h-0 !w-7 !p-0 shrink-0 text-base font-semibold leading-none text-muted-foreground hover:text-foreground"
                  aria-label="Move step up"
                  :disabled="index === 0"
                  @click="moveStepUp(section.key, index)"
                >
                  ↑
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  class="!h-7 !min-h-0 !w-7 !p-0 shrink-0 text-base font-semibold leading-none text-muted-foreground hover:text-foreground"
                  aria-label="Move step down"
                  :disabled="index >= getPlaywrightSteps(section.key).length - 1"
                  @click="moveStepDown(section.key, index)"
                >
                  ↓
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  class="!h-7 !min-h-0 !px-2 gap-1 shrink-0 text-destructive hover:bg-destructive/10 hover:text-destructive"
                  aria-label="Remove step"
                  @click="removeStep(section.key, index)"
                >
                  <Trash2 class="h-3.5 w-3.5" />
                  Remove
                </Button>
              </div>
            </div>

            <div class="space-y-1">
              <Label class="text-xs">Action</Label>
              <Select
                :model-value="step.action"
                :options="playwrightStepActionOptions"
                @update:model-value="updatePlaywrightStep(section.key, index, 'action', $event as PlaywrightStepAction)"
              />
            </div>

            <template v-if="step.action === 'navigate'">
              <div class="space-y-1">
                <Label class="text-xs">URL</Label>
                <ExpressionInput
                  :ref="(el) => bindPlaywrightExprSlotRef(`${section.key}-${index}-url`, el)"
                  :model-value="step.url || ''"
                  placeholder="https://example.com or $nodeLabel.body.text"
                  :rows="1"
                  :nodes="workflowStore.nodes"
                  :node-results="workflowStore.nodeResults"
                  :edges="workflowStore.edges"
                  :current-node-id="selectedNode.id"
                  :dialog-node-label="selectedNodeEvaluateDialogLabel"
                  :dialog-key-label="
                    playwrightStepDialogKey(
                      section.label,
                      index,
                      playwrightStepActionLabel(step.action),
                      'URL',
                    )
                  "
                  :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                  :navigation-index="playwrightExprNavGlobalIndexForStep(section.key, index, 'url')"
                  :navigation-total="playwrightExpressionNavPlan.total"
                  @navigate="handlePlaywrightExpressionFieldNavigate"
                  @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'url', $event)"
                />
                <p class="text-xs text-muted-foreground">
                  For textInput: <code class="font-mono">$nodeLabel.body.fieldKey</code> (e.g. $start.body.text)
                </p>
              </div>
            </template>

            <template
              v-if="['click', 'type', 'fill', 'getText', 'getAttribute', 'getHTML', 'hover', 'selectOption'].includes(step.action)"
            >
              <div class="space-y-1">
                <div class="flex items-center justify-between gap-2">
                  <Label class="text-xs">Selector</Label>
                  <Button
                    variant="ghost"
                    size="sm"
                    class="h-6 gap-1 text-xs"
                    @click="openSelectorPickerPlaywright(index, section.key)"
                  >
                    <MousePointerClick class="h-3 w-3" />
                    Pick from page
                  </Button>
                </div>
                <ExpressionInput
                  :ref="(el) => bindPlaywrightExprSlotRef(`${section.key}-${index}-selector`, el)"
                  :model-value="step.selector || ''"
                  placeholder="button#submit or #search"
                  :rows="1"
                  :nodes="workflowStore.nodes"
                  :node-results="workflowStore.nodeResults"
                  :edges="workflowStore.edges"
                  :current-node-id="selectedNode.id"
                  :dialog-node-label="selectedNodeEvaluateDialogLabel"
                  :dialog-key-label="
                    playwrightStepDialogKey(
                      section.label,
                      index,
                      playwrightStepActionLabel(step.action),
                      'Selector',
                    )
                  "
                  :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                  :navigation-index="playwrightExprNavGlobalIndexForStep(section.key, index, 'selector')"
                  :navigation-total="playwrightExpressionNavPlan.total"
                  @navigate="handlePlaywrightExpressionFieldNavigate"
                  @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'selector', $event)"
                />
              </div>
            </template>

            <template v-if="['type', 'fill'].includes(step.action)">
              <div class="space-y-1">
                <Label class="text-xs">{{ step.action === 'type' ? 'Text' : 'Value' }}</Label>
                <ExpressionInput
                  :ref="(el) => bindPlaywrightExprSlotRef(`${section.key}-${index}-typeFill`, el)"
                  :model-value="step.action === 'type' ? (step.text || '') : (step.value || '')"
                  :placeholder="step.action === 'type' ? 'Text to type' : 'Value to fill'"
                  :rows="1"
                  :nodes="workflowStore.nodes"
                  :node-results="workflowStore.nodeResults"
                  :edges="workflowStore.edges"
                  :current-node-id="selectedNode.id"
                  :dialog-node-label="selectedNodeEvaluateDialogLabel"
                  :dialog-key-label="
                    playwrightStepDialogKey(
                      section.label,
                      index,
                      playwrightStepActionLabel(step.action),
                      step.action === 'type' ? 'Text' : 'Value',
                    )
                  "
                  :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                  :navigation-index="playwrightExprNavGlobalIndexForStep(section.key, index, 'typeFill')"
                  :navigation-total="playwrightExpressionNavPlan.total"
                  @navigate="handlePlaywrightExpressionFieldNavigate"
                  @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                  @update:model-value="updatePlaywrightStep(section.key, index, step.action === 'type' ? 'text' : 'value', $event)"
                />
              </div>
            </template>

            <template v-if="step.action === 'getAttribute'">
              <div class="space-y-1">
                <Label class="text-xs">Attribute</Label>
                <Input
                  :model-value="step.attribute || ''"
                  placeholder="href, data-id, etc."
                  @update:model-value="updatePlaywrightStep(section.key, index, 'attribute', $event as string)"
                />
              </div>
            </template>

            <template
              v-if="['getText', 'getAttribute', 'getHTML', 'getVisibleTextOnPage', 'screenshot'].includes(step.action)"
            >
              <div class="space-y-1">
                <Label class="text-xs">Output Key</Label>
                <Input
                  :model-value="step.outputKey || ''"
                  placeholder="e.g. pageTitle, screenshot"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'outputKey', $event as string)"
                />
                <p class="text-xs text-muted-foreground">
                  Store result in ${{ selectedNode.data.label }}.results.key
                </p>
              </div>
            </template>

            <template v-if="step.action === 'wait'">
              <div class="space-y-1">
                <Label class="text-xs">Timeout (ms)</Label>
                <Input
                  type="number"
                  :model-value="step.timeout || 4000"
                  placeholder="4000"
                  min="0"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'timeout', $event ? parseInt($event as string) : 4000)"
                />
              </div>
            </template>

            <template v-if="step.action === 'refresh'">
              <div class="space-y-1">
                <Label class="text-xs">Reload timeout (ms, optional)</Label>
                <Input
                  type="number"
                  :model-value="step.timeout || ''"
                  placeholder="30000"
                  min="0"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'timeout', $event ? parseInt($event as string) : undefined)"
                />
                <p class="text-xs text-muted-foreground">
                  Reloads the current page. Leave empty to use the node timeout.
                </p>
              </div>
            </template>

            <template v-if="['scrollDown', 'scrollUp'].includes(step.action)">
              <div class="space-y-1">
                <Label class="text-xs">Amount (pixels)</Label>
                <Input
                  type="number"
                  :model-value="step.amount ?? 300"
                  placeholder="300"
                  min="1"
                  @update:model-value="updatePlaywrightStep(section.key, index, 'amount', $event ? parseInt($event as string) : 300)"
                />
                <p class="text-xs text-muted-foreground">
                  Pixels to scroll (default 300)
                </p>
              </div>
            </template>

            <template v-if="step.action === 'aiStep'">
              <div class="space-y-2 p-2 rounded-md bg-muted/50 border border-border/50">
                <p class="text-xs text-muted-foreground">
                  AI analyzes page HTML (+ optional screenshot) and returns Playwright actions. Useful for dynamic
                  sites.
                </p>
                <div class="space-y-1">
                  <Label class="text-xs">Instructions</Label>
                  <ExpressionInput
                    :ref="(el) => bindPlaywrightExprSlotRef(`${section.key}-${index}-instructions`, el)"
                    :model-value="step.instructions || ''"
                    placeholder="e.g. Click the login button, fill email field with test@example.com"
                    :rows="3"
                    :nodes="workflowStore.nodes"
                    :node-results="workflowStore.nodeResults"
                    :edges="workflowStore.edges"
                    :current-node-id="selectedNode.id"
                    :dialog-node-label="selectedNodeEvaluateDialogLabel"
                    :dialog-key-label="
                      playwrightStepDialogKey(
                        section.label,
                        index,
                        playwrightStepActionLabel(step.action),
                        'Instructions',
                      )
                    "
                    :navigation-enabled="playwrightExpressionNavPlan.total > 1"
                    :navigation-index="playwrightExprNavGlobalIndexForStep(section.key, index, 'instructions')"
                    :navigation-total="playwrightExpressionNavPlan.total"
                    @navigate="handlePlaywrightExpressionFieldNavigate"
                    @register-field-index="onPlaywrightRegisterExpressionFieldIndex"
                    @update:model-value="updatePlaywrightStep(section.key, index, 'instructions', $event)"
                  />
                </div>
                <div class="space-y-1">
                  <Label class="text-xs">Credential</Label>
                  <Select
                    :model-value="step.credentialId || ''"
                    :options="credentialOptions"
                    @update:model-value="(v) => { updatePlaywrightStep(section.key, index, 'credentialId', v); loadPlaywrightAiStepModels(v as string); }"
                  />
                </div>
                <div
                  class="space-y-1"
                  data-testid="playwright-ai-step-model-field"
                >
                  <Label class="text-xs">Model</Label>
                  <SearchableSelect
                    :model-value="step.model || ''"
                    :options="playwrightAiStepModelOptions(step.credentialId, step.model)"
                    :placeholder="step.credentialId ? 'Select model...' : 'Select credential first...'"
                    search-placeholder="Search models..."
                    :empty-text="step.credentialId ? 'No models found.' : 'Select a credential first.'"
                    :disabled="!step.credentialId"
                    @update:model-value="updatePlaywrightStep(section.key, index, 'model', $event || '')"
                  />
                </div>
                <div class="flex flex-col gap-2 pt-1">
                  <div class="flex items-center gap-2">
                    <input
                      :id="`ai-step-log-${section.key}-${index}`"
                      type="checkbox"
                      class="h-4 w-4 rounded border-input bg-background"
                      :checked="step.logStepsToConsole === true"
                      @change="updatePlaywrightStep(section.key, index, 'logStepsToConsole', ($event.target as HTMLInputElement).checked)"
                    >
                    <Label
                      :for="`ai-step-log-${section.key}-${index}`"
                      class="text-xs font-normal"
                    >
                      Log steps to console
                    </Label>
                  </div>
                  <div class="flex items-center gap-2">
                    <input
                      :id="`ai-step-save-${section.key}-${index}`"
                      type="checkbox"
                      class="h-4 w-4 rounded border-input bg-background"
                      :checked="step.saveStepsForFuture === true"
                      @change="updatePlaywrightStep(section.key, index, 'saveStepsForFuture', ($event.target as HTMLInputElement).checked)"
                    >
                    <Label
                      :for="`ai-step-save-${section.key}-${index}`"
                      class="text-xs font-normal"
                    >
                      Save steps for future usages
                    </Label>
                  </div>
                  <div class="flex items-center gap-2">
                    <input
                      :id="`ai-step-screenshot-${section.key}-${index}`"
                      type="checkbox"
                      class="h-4 w-4 rounded border-input bg-background"
                      :checked="step.sendScreenshot === true"
                      @change="updatePlaywrightStep(section.key, index, 'sendScreenshot', ($event.target as HTMLInputElement).checked)"
                    >
                    <Label
                      :for="`ai-step-screenshot-${section.key}-${index}`"
                      class="text-xs font-normal"
                    >
                      Send screenshot to LLM
                    </Label>
                  </div>
                  <div class="flex flex-col gap-0.5">
                    <div class="flex items-center gap-2">
                      <input
                        :id="`ai-step-auto-heal-${section.key}-${index}`"
                        type="checkbox"
                        class="h-4 w-4 rounded border-input bg-background"
                        :checked="step.autoHealMode === true"
                        @change="updatePlaywrightStep(section.key, index, 'autoHealMode', ($event.target as HTMLInputElement).checked)"
                      >
                      <Label
                        :for="`ai-step-auto-heal-${section.key}-${index}`"
                        class="text-xs font-normal"
                      >
                        Auto heal mode
                      </Label>
                    </div>
                    <p class="text-xs text-muted-foreground pl-6">
                      If selector fails 2x, ask LLM for text/role-based alternative and retry
                    </p>
                  </div>
                </div>
                <div class="space-y-1 pt-1">
                  <Label
                    :for="`playwright-${section.key}-${index}-ai-step-timeout`"
                    class="text-xs"
                  >Timeout (ms) <span
                    class="text-muted-foreground font-normal"
                  >(optional)</span></Label>
                  <Input
                    :id="`playwright-${section.key}-${index}-ai-step-timeout`"
                    type="number"
                    :model-value="getAiStepTimeoutDraft(section.key, index)"
                    placeholder="30000"
                    :min="PLAYWRIGHT_AI_STEP_TIMEOUT_MIN_MS"
                    :max="PLAYWRIGHT_AI_STEP_TIMEOUT_MAX_MS"
                    :error="Boolean(getAiStepTimeoutError(section.key, index))"
                    @focus="handleAiStepTimeoutFocus(section.key, index)"
                    @update:model-value="handleAiStepTimeoutInput(section.key, index, $event)"
                    @blur="handleAiStepTimeoutBlur(section.key, index)"
                  />
                  <p
                    v-if="getAiStepTimeoutError(section.key, index)"
                    class="text-xs text-destructive"
                  >
                    {{ getAiStepTimeoutError(section.key, index) }}
                  </p>
                  <p class="text-xs text-muted-foreground">
                    Timeout for LLM API call (default 30000 ms = 30 s)
                  </p>
                </div>
                <div
                  v-if="step.savedSteps?.length"
                  class="mt-2 pt-2 border-t border-border/50 space-y-1"
                >
                  <Label class="text-xs text-muted-foreground">
                    Saved steps ({{ step.savedSteps.length }}) — will be reused without LLM call
                  </Label>
                  <div class="space-y-1">
                    <div
                      v-for="(s, i) in step.savedSteps"
                      :key="`${section.key}-${index}-${i}`"
                      class="rounded border border-border/50 bg-background/50 overflow-hidden"
                    >
                      <div class="flex items-center gap-1 px-2 py-1.5 min-h-0">
                        <button
                          type="button"
                          class="flex-1 min-w-0 flex items-center gap-2 text-left text-xs font-mono text-muted-foreground hover:bg-muted/50 transition-colors rounded py-0.5 -mx-1 px-1"
                          @click="expandedSavedStepKey = expandedSavedStepKey === savedStepKey(section.key, index, i) ? null : savedStepKey(section.key, index, i)"
                        >
                          <span class="truncate">{{ formatSavedStep(s) }}</span>
                          <ChevronDown
                            v-if="expandedSavedStepKey === savedStepKey(section.key, index, i)"
                            class="h-3 w-3 shrink-0"
                          />
                          <ChevronRight
                            v-else
                            class="h-3 w-3 shrink-0"
                          />
                        </button>
                        <button
                          type="button"
                          class="shrink-0 flex items-center justify-center w-8 h-8 rounded-md text-red-500 hover:bg-red-500/10 transition-colors"
                          aria-label="Remove saved step"
                          @click="removePlaywrightStepSavedStep(section.key, index, i)"
                        >
                          <Trash2 class="h-4 w-4" />
                        </button>
                      </div>
                      <div
                        v-if="expandedSavedStepKey === savedStepKey(section.key, index, i)"
                        class="px-2 pb-2 pt-1 space-y-1.5 border-t border-border/50"
                      >
                        <div class="space-y-1">
                          <Label class="text-xs">Action</Label>
                          <div
                            class="font-mono text-xs h-7 px-2 py-1.5 rounded-md bg-muted/50 text-muted-foreground border border-transparent"
                          >
                            {{ s.action }}
                          </div>
                        </div>
                        <div
                          v-if="['click', 'fill', 'type', 'hover', 'selectOption'].includes(s.action)"
                          class="space-y-1"
                        >
                          <Label class="text-xs">Selector</Label>
                          <Input
                            :model-value="s.selector ?? ''"
                            placeholder="e.g. button[type=submit]"
                            class="font-mono text-xs h-7"
                            @update:model-value="updatePlaywrightStepSavedStep(section.key, index, i, 'selector', $event || undefined)"
                          />
                        </div>
                        <div
                          v-if="s.action === 'type'"
                          class="space-y-1"
                        >
                          <Label class="text-xs">Text</Label>
                          <Input
                            :model-value="s.text ?? ''"
                            placeholder="Text to type"
                            class="font-mono text-xs h-7"
                            @update:model-value="updatePlaywrightStepSavedStep(section.key, index, i, 'text', $event)"
                          />
                        </div>
                        <div
                          v-if="['fill', 'selectOption'].includes(s.action)"
                          class="space-y-1"
                        >
                          <Label class="text-xs">Value</Label>
                          <Input
                            :model-value="s.value ?? ''"
                            placeholder="Value"
                            class="font-mono text-xs h-7"
                            @update:model-value="updatePlaywrightStepSavedStep(section.key, index, i, 'value', $event)"
                          />
                        </div>
                        <div
                          v-if="s.action === 'wait'"
                          class="space-y-1"
                        >
                          <Label class="text-xs">Timeout (ms)</Label>
                          <Input
                            type="number"
                            :model-value="s.timeout ?? 2000"
                            placeholder="2000"
                            min="0"
                            class="font-mono text-xs h-7"
                            @update:model-value="updatePlaywrightStepSavedStep(section.key, index, i, 'timeout', $event ? parseInt(String($event), 10) : undefined)"
                          />
                        </div>
                        <div
                          v-if="['scrollDown', 'scrollUp'].includes(s.action)"
                          class="space-y-1"
                        >
                          <Label class="text-xs">Amount (px)</Label>
                          <Input
                            type="number"
                            :model-value="s.amount ?? 300"
                            placeholder="300"
                            min="0"
                            class="font-mono text-xs h-7"
                            @update:model-value="updatePlaywrightStepSavedStep(section.key, index, i, 'amount', $event ? parseInt(String($event), 10) : undefined)"
                          />
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </template>

            <div
              v-if="
                !['navigate', 'wait', 'scrollDown', 'scrollUp'].includes(step.action)
                  && (step.selector || step.action === 'getVisibleTextOnPage')
              "
              class="space-y-1"
            >
              <Label class="text-xs">Step Timeout (ms, optional)</Label>
              <Input
                type="number"
                :model-value="step.timeout || ''"
                placeholder="30000"
                min="0"
                @update:model-value="updatePlaywrightStep(section.key, index, 'timeout', $event ? parseInt($event as string) : undefined)"
              />
            </div>
          </div>

          <p
            v-if="!getPlaywrightSteps(section.key).length"
            class="text-xs text-muted-foreground"
          >
            {{ section.emptyText }}
          </p>
        </div>
      </template>
    </div>

    <div class="space-y-2 pt-2 border-t">
      <div class="flex flex-col gap-1">
        <div class="flex items-center gap-2">
          <input
            id="playwright-headless"
            type="checkbox"
            class="h-4 w-4 rounded border-input bg-background"
            :checked="selectedNode.data.playwrightHeadless !== false"
            @change="updateNodeData('playwrightHeadless', ($event.target as HTMLInputElement).checked)"
          >
          <Label
            for="playwright-headless"
            class="text-sm font-normal"
          >
            Headless mode
          </Label>
        </div>
        <p class="text-xs text-muted-foreground">
          Only applies in local development. Docker always runs headless (no display).
        </p>
      </div>
      <div
        class="flex flex-col gap-1"
        data-testid="playwright-stealth-field"
      >
        <div class="flex items-center gap-2">
          <input
            id="playwright-stealth"
            type="checkbox"
            class="h-4 w-4 rounded border-input bg-background"
            :checked="selectedNode.data.playwrightStealth === true"
            @change="updateNodeData('playwrightStealth', ($event.target as HTMLInputElement).checked)"
          >
          <Label
            for="playwright-stealth"
            class="text-sm font-normal"
          >
            Reduce automation flags
          </Label>
        </div>
        <p class="text-xs text-muted-foreground">
          Steps mode only. Uses a standard Chrome user agent and turns off common Playwright signals so sites are less likely to treat the session as a bot.
        </p>
      </div>
      <div class="flex flex-col gap-1">
        <div class="flex items-center gap-2">
          <input
            id="playwright-capture-network"
            type="checkbox"
            class="h-4 w-4 rounded border-input bg-background"
            :checked="selectedNode.data.playwrightCaptureNetwork === true"
            @change="updateNodeData('playwrightCaptureNetwork', ($event.target as HTMLInputElement).checked)"
          >
          <Label
            for="playwright-capture-network"
            class="text-sm font-normal"
          >
            Capture network requests
          </Label>
        </div>
        <p class="text-xs text-muted-foreground">
          Capture JSON API responses, headers, and cookies during execution.
        </p>
      </div>
      <div class="space-y-1">
        <Label
          for="playwright-timeout"
          class="text-xs"
        >Timeout (ms)</Label>
        <Input
          id="playwright-timeout"
          type="number"
          :model-value="playwrightTimeoutDraft"
          placeholder="30000"
          :min="PLAYWRIGHT_TIMEOUT_MIN_MS"
          :max="PLAYWRIGHT_TIMEOUT_MAX_MS"
          :error="Boolean(playwrightTimeoutError)"
          @focus="handlePlaywrightTimeoutFocus"
          @update:model-value="handlePlaywrightTimeoutInput($event)"
          @blur="handlePlaywrightTimeoutBlur"
        />
        <p
          v-if="playwrightTimeoutError"
          class="text-xs text-destructive"
        >
          {{ playwrightTimeoutError }}
        </p>
      </div>
    </div>

    <div class="space-y-2 pt-2 border-t">
      <Label class="text-muted-foreground">Output</Label>
      <div class="text-xs font-mono space-y-1 text-muted-foreground">
        <div>${{ selectedNode.data.label }}.status - "ok" on success</div>
        <div>${{ selectedNode.data.label }}.results - Output from getText/getAttribute/getHTML/getVisibleTextOnPage/screenshot</div>
        <div>${{ selectedNode.data.label }}.screenshot - Base64 screenshot if step has outputKey</div>
        <div v-if="selectedNode.data.playwrightCaptureNetwork || selectedNode.data.playwrightAuthEnabled">
          ${{ selectedNode.data.label }}.cookies - HTTP cookies
        </div>
        <template v-if="selectedNode.data.playwrightCaptureNetwork">
          <div>${{ selectedNode.data.label }}.networkRequests - Captured JSON responses (max 200)</div>
          <div>${{ selectedNode.data.label }}.localStorage - Browser localStorage key-value pairs</div>
          <div>${{ selectedNode.data.label }}.sessionStorage - Browser sessionStorage key-value pairs</div>
        </template>
      </div>
    </div>
  </template>
</template>
