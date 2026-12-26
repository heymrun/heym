import { computed, nextTick, onUnmounted, reactive, ref, watch } from "vue";
import DOMPurify from "dompurify";
import { marked } from "marked";

import type { ClarifyAnswer, ClarifyQuestion } from "@/types/clarify";
import type { CredentialListItem, LLMModel } from "@/types/credential";
import { useAiDefaults } from "@/composables/useAiDefaults";
import { defaultModelId } from "@/lib/modelChoice";
import { aiApi, credentialsApi } from "@/services/api";
import { extractClarifyBlock, serializeAnswers, stripClarifyBlock } from "@/utils/parseClarify";
import { randomUUID } from "@/lib/uuid";

export interface DocsChatDialogProps {
  open: boolean;
  docPath: string | null;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
}

interface SelectOption {
  value: string;
  label: string;
}

const MAX_CONTEXT_MESSAGES = 25;

export function useDocsChatDialog(props: DocsChatDialogProps, onClose: () => void) {
  const aiDefaults = useAiDefaults();
  const credentials = ref<CredentialListItem[]>([]);
  const models = ref<LLMModel[]>([]);
  const selectedCredentialId = ref("");
  const selectedModel = ref("");
  const loadingModels = ref(false);
  const modelsLoadFailed = ref(false);
  const messages = ref<ChatMessage[]>([]);
  const answeredClarify = reactive(new Set<string>());
  const conversationId = ref(randomUUID());
  const inputText = ref("");
  const streaming = ref(false);
  const steps = ref<string[]>([]);
  const hasClearableContent = computed(() => messages.value.length > 0 || inputText.value.trim().length > 0 || streaming.value);
  const messagesContainer = ref<HTMLElement | null>(null);
  const chatInputRef = ref<HTMLTextAreaElement | null>(null);
  const activeAbortController = ref<AbortController | null>(null);
  const activeAssistantMessageId = ref<string | null>(null);
  const copiedMessageId = ref<string | null>(null);
  const credentialOptions = computed<SelectOption[]>(() =>
    credentials.value.map((credential) => ({
      value: credential.id,
      label: credential.name,
    })),
  );
  const modelOptions = computed<SelectOption[]>(() =>
    models.value.map((model) => ({
      value: model.id,
      label: model.name,
    })),
  );
  const credentialSelectPlaceholder = computed<string>(() =>
    credentials.value.length === 0 ? "No credentials" : "Select credential...",
  );
  const modelSelectPlaceholder = computed<string>(() => {
    if (loadingModels.value) return "Loading...";
    if (modelsLoadFailed.value) return "Failed to load";
    if (!selectedCredentialId.value) return "Select credential first";
    return "Select model...";
  });
  let activeStreamSequence = 0;
  let activeFlushPromise: Promise<void> = Promise.resolve();
  let copiedMessageIdTimeout: ReturnType<typeof setTimeout> | null = null;

  function pickDefaultModel(modelList: LLMModel[]): string {
    if (modelList.length === 0) return "";
    const lower = (value: string) => value.toLowerCase();
    const isPreferred = (model: LLMModel) => lower(model.name).includes("cerebras") || lower(model.name).includes("glm") || lower(model.id).includes("cerebras") || lower(model.id).includes("glm");
    const preferred = modelList.filter(isPreferred);
    return preferred.length > 0 ? preferred[preferred.length - 1].id : defaultModelId(modelList);
  }

  async function loadCredentials(): Promise<void> {
    try {
      credentials.value = await credentialsApi.listLLM();
      if (credentials.value.length > 0 && !selectedCredentialId.value)
        selectedCredentialId.value = aiDefaults.resolveCredentialId(credentials.value, {}) ?? "";
    } catch {
      credentials.value = [];
    }
  }

  async function loadModels(): Promise<void> {
    if (!selectedCredentialId.value) {
      models.value = [];
      modelsLoadFailed.value = false;
      selectedModel.value = "";
      return;
    }
    loadingModels.value = true;
    modelsLoadFailed.value = false;
    models.value = [];
    selectedModel.value = "";
    try {
      models.value = await credentialsApi.getModels(selectedCredentialId.value);
      selectedModel.value =
        models.value.length > 0
          ? (aiDefaults.resolveModel(selectedCredentialId.value, models.value, {}) ??
            pickDefaultModel(models.value))
          : "";
    } catch {
      models.value = [];
      modelsLoadFailed.value = true;
      selectedModel.value = "";
    } finally {
      loadingModels.value = false;
    }
  }

  function focusChatInput(): void { nextTick(() => chatInputRef.value?.focus()); }
  function scrollToBottom(): void { nextTick(() => messagesContainer.value?.scrollTo({ top: messagesContainer.value.scrollHeight, behavior: "smooth" })); }
  function scrollToBottomImmediate(): void { if (messagesContainer.value) messagesContainer.value.scrollTop = messagesContainer.value.scrollHeight; }
  function bumpStreamSequence(): number {
    activeStreamSequence += 1;
    activeFlushPromise = Promise.resolve();
    return activeStreamSequence;
  }

  function queueStreamChunk(assistantId: string, chunk: string, sequence: number): void {
    const sliceSize = chunk.length > 120 ? 18 : 8;
    activeFlushPromise = activeFlushPromise.then(async () => {
      for (let index = 0; index < chunk.length; index += sliceSize) {
        if (sequence !== activeStreamSequence) return;
        const message = messages.value.find((entry) => entry.id === assistantId);
        if (!message || message.role !== "assistant") return;
        message.content += chunk.slice(index, index + sliceSize);
        await nextTick();
        scrollToBottomImmediate();
        if (index + sliceSize < chunk.length) await new Promise((resolve) => window.setTimeout(resolve, 14));
      }
    });
  }

  function renderMarkdown(content: string): string {
    if (!content) return "";
    const html = marked(content, { breaks: true, gfm: true }) as string;
    return DOMPurify.sanitize(html, {
      ALLOWED_TAGS: ["p", "br", "strong", "em", "u", "s", "code", "pre", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "a", "hr", "table", "thead", "tbody", "tr", "th", "td", "img"],
      ALLOWED_ATTR: ["href", "target", "rel", "src", "alt"],
    });
  }

  function resetSession(): void {
    bumpStreamSequence();
    activeAbortController.value?.abort();
    messages.value = [];
    answeredClarify.clear();
    conversationId.value = randomUUID();
    inputText.value = "";
    streaming.value = false;
    steps.value = [];
    activeAbortController.value = null;
    activeAssistantMessageId.value = null;
  }

  function clearChat(): void {
    resetSession();
    nextTick(focusChatInput);
  }

  function buildConversationHistory(): Array<{ role: "user" | "assistant"; content: string }> {
    return messages.value.filter((message) => message.role === "user" || message.role === "assistant").slice(0, -2).slice(-MAX_CONTEXT_MESSAGES).map((message) => ({ role: message.role, content: message.content }));
  }

  function canSend(): boolean {
    return !streaming.value && !!selectedCredentialId.value && !!selectedModel.value;
  }

  function sendText(text: string): void {
    messages.value.push({ id: randomUUID(), role: "user", content: text });
    const assistantId = randomUUID();
    messages.value.push({ id: assistantId, role: "assistant", content: "" });
    activeAssistantMessageId.value = assistantId;
    streaming.value = true;
    steps.value = [];
    const streamSequence = bumpStreamSequence();
    const abortController = new AbortController();
    activeAbortController.value = abortController;
    aiApi.dashboardChatStream(
      {
        credentialId: selectedCredentialId.value,
        model: selectedModel.value,
        message: text,
        conversationHistory: buildConversationHistory(),
        conversationId: conversationId.value,
        chatSurface: "documentation",
        userRules: props.docPath ? `The user is currently reading the Heym documentation page: /docs/${props.docPath}. Prioritize answers relevant to this page.` : undefined,
        clientLocalDatetime: new Date().toLocaleString(),
      },
      (chunk) => queueStreamChunk(assistantId, chunk, streamSequence),
      () => {
        void activeFlushPromise.finally(() => {
          if (streamSequence !== activeStreamSequence) return;
          streaming.value = false;
          activeAbortController.value = null;
          activeAssistantMessageId.value = null;
        });
      },
      (error) => {
        void activeFlushPromise.finally(() => {
          if (streamSequence !== activeStreamSequence) return;
          streaming.value = false;
          activeAbortController.value = null;
          activeAssistantMessageId.value = null;
          if (error.name === "AbortError") return;
          const message = messages.value.find((entry) => entry.id === assistantId);
          if (message && message.role === "assistant") message.content = message.content || `Error: ${error.message}`;
        });
      },
      abortController.signal,
      (label) => { steps.value = [...steps.value, label]; },
    );
  }

  function handleSubmit(): void {
    const text = inputText.value.trim();
    if (!text || !canSend()) return;
    inputText.value = "";
    sendText(text);
  }

  function clarifyFor(message: ChatMessage): ClarifyQuestion[] | null {
    if (message.role !== "assistant" || !message.content) return null;
    // A half-streamed block would render a half-built card.
    if (streaming.value && activeAssistantMessageId.value === message.id) return null;
    return extractClarifyBlock(message.content);
  }

  function renderAssistantMarkdown(message: ChatMessage): string {
    return renderMarkdown(clarifyFor(message) ? stripClarifyBlock(message.content) : message.content);
  }

  function handleClarifySubmit(message: ChatMessage, answers: ClarifyAnswer[]): void {
    const questions = clarifyFor(message);
    if (!questions || answeredClarify.has(message.id) || !canSend()) return;
    answeredClarify.add(message.id);
    sendText(serializeAnswers(questions, answers));
  }

  function stopStreaming(): void {
    if (!streaming.value) return;
    bumpStreamSequence();
    activeAbortController.value?.abort();
    streaming.value = false;
    const assistantId = activeAssistantMessageId.value;
    if (assistantId) {
      const index = messages.value.findIndex((message) => message.id === assistantId);
      const message = index >= 0 ? messages.value[index] : null;
      if (message && message.role === "assistant" && !message.content.trim()) messages.value.splice(index, 1);
    }
    activeAbortController.value = null;
    activeAssistantMessageId.value = null;
    steps.value = [];
    focusChatInput();
  }

  async function copyMessageContent(message: ChatMessage): Promise<void> {
    const text = message.content || "";
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      copiedMessageId.value = message.id;
      if (copiedMessageIdTimeout) clearTimeout(copiedMessageIdTimeout);
      copiedMessageIdTimeout = setTimeout(() => {
        copiedMessageId.value = null;
      }, 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  function handleKeydown(event: KeyboardEvent): void {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); handleSubmit(); }
  }

  function handleClose(): void { resetSession(); onClose(); }

  watch(selectedCredentialId, () => { void loadModels(); });
  watch(() => messages.value.length, scrollToBottom, { flush: "post" });
  watch(() => messages.value.at(-1)?.content, () => { if (streaming.value) nextTick(scrollToBottomImmediate); }, { flush: "post" });
  watch([selectedCredentialId, selectedModel], () => { if (props.open && selectedCredentialId.value && selectedModel.value) focusChatInput(); });
  watch(() => props.open, (open) => {
    if (open) {
      if (credentials.value.length === 0) void loadCredentials();
      else if (selectedCredentialId.value && models.value.length === 0 && !loadingModels.value) void loadModels();
      focusChatInput();
      return;
    }
    resetSession();
  }, { immediate: true });

  onUnmounted(() => {
    activeAbortController.value?.abort();
    if (copiedMessageIdTimeout) clearTimeout(copiedMessageIdTimeout);
  });

  return {
    selectedCredentialId,
    selectedModel,
    loadingModels,
    modelsLoadFailed,
    credentialOptions,
    modelOptions,
    credentialSelectPlaceholder,
    modelSelectPlaceholder,
    messages,
    inputText,
    streaming,
    steps,
    hasClearableContent,
    copiedMessageId,
    messagesContainer,
    chatInputRef,
    renderMarkdown,
    answeredClarify,
    clarifyFor,
    renderAssistantMarkdown,
    handleClarifySubmit,
    clearChat,
    copyMessageContent,
    handleSubmit,
    stopStreaming,
    handleKeydown,
    handleClose,
  };
}
