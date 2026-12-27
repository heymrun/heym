<script setup lang="ts">
import { ref, reactive, watch, nextTick, onMounted, computed, onUnmounted } from "vue";
import { useRouter } from "vue-router";
import {
  Send,
  Bot,
  Loader2,
  ChevronRight,
  ExternalLink,
  Play,
  Square,
  Mic,
  MicOff,
  Paperclip,
  Pencil,
  TriangleAlert,
  AudioLines,
} from "lucide-vue-next";

import type { Message, WorkflowPreview } from "@/types/chat";
import ChatAnnotateLayer from "@/components/Chat/ChatAnnotateLayer.vue";
import ChatAnnotationQuotes from "@/components/Chat/ChatAnnotationQuotes.vue";
import ChatAnnotationTray from "@/components/Chat/ChatAnnotationTray.vue";
import ChatBrowserView from "@/components/Chat/ChatBrowserView.vue";
import ChatToolCall from "@/components/Chat/ChatToolCall.vue";
import ChatBubbleResizer from "@/components/Chat/ChatBubbleResizer.vue";
import ChatContextBadge from "@/components/Chat/ChatContextBadge.vue";
import ChatAttachmentChips from "@/components/Chat/ChatAttachmentChips.vue";
import ChatContextChips from "@/components/Chat/ChatContextChips.vue";
import ChatEvalSuiteCards from "@/components/Chat/ChatEvalSuiteCards.vue";
import ChatMessageActions from "@/components/Chat/ChatMessageActions.vue";
import ChatMessageEditor from "@/components/Chat/ChatMessageEditor.vue";
import ChatMessageQueue from "@/components/Chat/ChatMessageQueue.vue";
import ChatMessageTime from "@/components/Chat/ChatMessageTime.vue";
import ChatPromptGhost from "@/components/Chat/ChatPromptGhost.vue";
import ChatReplyVersions from "@/components/Chat/ChatReplyVersions.vue";
import ChatScrollDownButton from "@/components/Chat/ChatScrollDownButton.vue";
import ReadonlyCanvasPreview from "@/components/Canvas/ReadonlyCanvasPreview.vue";
import Button from "@/components/ui/Button.vue";
import ClarifyCard from "@/components/ui/ClarifyCard.vue";
import ImageLightbox from "@/components/ui/ImageLightbox.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import Tooltip from "@/components/ui/Tooltip.vue";
import UserAvatar from "@/components/ui/UserAvatar.vue";
import type { ClarifyAnswer, ClarifyQuestion } from "@/types/clarify";
import {
  extractClarifyBlock,
  serializeAnswers,
  stripClarifyBlock,
} from "@/utils/parseClarify";
import {
  appendChatAnnotations,
  extractChatAnnotations,
  type ChatAnnotation,
} from "@/lib/chatAnnotations";
import {
  appendChatContext,
  CHAT_CONTEXT_DRAFT_EVENT,
  consumeChatContextDraft,
  extractChatContext,
  type ChatContextItem,
  type ExtractedChatContext,
} from "@/lib/chatContext";
import { isBrowserLive, isBrowserPaused } from "@/lib/chatBrowser";
import { editableMessage, editedMessageContent } from "@/lib/chatMessageEdit";
import { vCodeCopy } from "@/lib/codeCopy";
import { estimateTokens } from "@/lib/contextEstimator";
import { markdownToPlainText, renderMarkdown } from "@/lib/markdown";
import { replyStartedAt } from "@/lib/messageTime";
import { aiApi, chatApi, getErrorDetail } from "@/services/api";
import { canRegenerate } from "@/lib/replyVersions";
import { useBubbleWidths } from "@/composables/useBubbleWidths";
import { useChatFollow } from "@/composables/useChatFollow";
import { refreshLiveActivity } from "@/composables/useLiveActivity";
import { useTabReturn } from "@/composables/useTabReturn";
import { useNextPromptSuggestion } from "@/composables/useNextPromptSuggestion";
import { useChatModelSelection } from "@/composables/useChatModelSelection";
import { useDictation } from "@/composables/useDictation";
import { splitAttachmentBlocks } from "@/lib/chatAttachment";
import { pastedFiles, transferFiles, useFileAttachment } from "@/composables/useFileAttachment";
import { useQuickPrompts } from "@/composables/useQuickPrompts";
import { useThinkingWord } from "@/composables/useThinkingWord";
import { showsThinkingBubble, visibleDraft } from "@/lib/chatLive";
import {
  consumeShowcaseChatDraft,
  SHOWCASE_CHAT_DRAFT_EVENT,
} from "@/features/showcase/showcaseChatDraft";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import { useVoiceStore } from "@/stores/voice";
import { useTextToSpeech } from "@/composables/useTextToSpeech";
import InteractiveVoiceMode from "@/components/Chat/InteractiveVoiceMode.vue";

interface Props {
  conversationId: string;
}

const props = defineProps<Props>();

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const CHAT_SCROLLBAR_VERTICAL_INSET_PX = 12;

const chatStore = useChatStore();
const authStore = useAuthStore();
const router = useRouter();

const input = ref("");
/** Context chips handed over by another screen; appended to the next message on send. */
const contextItems = ref<ChatContextItem[]>([]);
/** Passages marked in earlier messages, each with a note; they go with the next message. */
const annotations = ref<ChatAnnotation[]>([]);
const chatRootRef = ref<HTMLDivElement | null>(null);
const chatInputRef = ref<HTMLTextAreaElement | null>(null);
const messagesScrollRef = ref<HTMLDivElement | null>(null);
const messagesContentRef = ref<HTMLDivElement | null>(null);
const chatScrollbarTrackRef = ref<HTMLDivElement | null>(null);
/** The empty conversation's quick prompts stand in for messages. */
const isWelcomeShown = computed(
  () =>
    isShowingConversation.value &&
    messages.value.length === 0 &&
    !isThisConvStreaming.value &&
    !chatStore.isLoadingMessages,
);
// The list follows new text only while the reader is at its end; the arrow brings them back.
const {
  away: scrolledAway,
  fresh: newMessagesBelow,
  onScroll: onFollowScroll,
  onReaderInput,
  open: openMessages,
  follow: followMessages,
  toEnd: scrollToLatest,
  hold: holdMessages,
  release: releaseMessages,
} = useChatFollow(messagesScrollRef, messagesContentRef, isWelcomeShown);
const fileInputRef = ref<HTMLInputElement | null>(null);

const {
  credentials,
  selectedCredentialId,
  selectedModel,
  credentialOptions,
  modelOptions,
  isLoadingModels,
  modelsLoadFailed,
  credentialError,
  modelPlaceholder: modelSelectPlaceholder,
  loadCredentials: loadCredentialList,
  applySavedSelection,
  selectCredential,
} = useChatModelSelection({
  onModelsSettled: () => {
    focusInputWhenReady();
    void _maybeLoadContextSummary();
  },
});

const copiedMessageId = ref<string | null>(null);
const { widths: bubbleWidths, setWidth: setBubbleWidth } = useBubbleWidths();
// Edit and resend: the user message open in the inline editor.
const editingMessageId = ref<string | null>(null);
const editError = ref<string | null>(null);
const isSavingEdit = ref(false);
const isFixingTranscription = ref(false);
// Dictation fills the message box; stopping it asks the model to clean the text up.
const dictation = useDictation({
  lang: "tr-TR",
  onStart: () => {
    input.value = "";
  },
  onTranscript: (text) => {
    input.value = text;
    nextTick(resizeChatInput);
  },
  onStop: fixTranscriptionIfNeeded,
});
const isSpeechSupported = dictation.supported;
const isListening = dictation.listening;
const toggleSpeechInput = dictation.toggle;
const imageLightboxSrc = ref<string | null>(null);
const imageLightboxSrcs = ref<string[]>([]);

function openImageLightbox(src: string, gallery: readonly string[]): void {
  const unique = [...new Set(gallery.length > 0 ? gallery : [src])];
  if (!unique.includes(src)) {
    unique.unshift(src);
  }
  imageLightboxSrcs.value = unique;
  imageLightboxSrc.value = src;
}

function closeImageLightbox(): void {
  imageLightboxSrc.value = null;
  imageLightboxSrcs.value = [];
}
const selectedWorkflowPreviewNodes = ref<Record<string, Record<string, unknown> | null>>({});
const chatScrollbarThumbTop = ref(0);
const chatScrollbarThumbHeight = ref(44);
const isDraggingChatScrollbar = ref(false);
let copiedMessageIdTimeout: ReturnType<typeof setTimeout> | null = null;
let messagesResizeObserver: ResizeObserver | null = null;
let chatScrollbarDragStartY = 0;
let chatScrollbarDragStartScrollTop = 0;

const {
  attachedFiles,
  attachmentErrors,
  attachmentLoading,
  attachmentPayloads,
  addFiles,
  removeAttachment,
  dismissAttachmentErrors,
  clearAttachments,
} = useFileAttachment();
const { editingIndex: qpEditingIndex, editingValue: qpEditingValue, startEdit: qpStartEdit, commitEdit: qpCommitEdit, onEditKeydown: qpOnEditKeydown } =
  useQuickPrompts();

const isDraggingFile = ref(false);
let dragCounter = 0;

function handleDragEnter(event: DragEvent): void {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();
  dragCounter++;
  isDraggingFile.value = true;
}

function handleDragOver(event: DragEvent): void {
  if (!event.dataTransfer?.types.includes("Files")) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
}

function handleDragLeave(): void {
  dragCounter--;
  if (dragCounter <= 0) {
    dragCounter = 0;
    isDraggingFile.value = false;
  }
}

function handleDrop(event: DragEvent): void {
  event.preventDefault();
  dragCounter = 0;
  isDraggingFile.value = false;
  void addFiles(transferFiles(event.dataTransfer));
}

/** Pasted files (a screenshot, files copied in a file manager) attach; pasted text stays text. */
function handlePaste(event: ClipboardEvent): void {
  const files = pastedFiles(event.clipboardData);
  if (files.length === 0) return;
  event.preventDefault();
  void addFiles(files);
}

const isShowingConversation = computed(
  () => chatStore.activeConversation?.id === props.conversationId,
);
const isTitleLoading = computed(() => !isShowingConversation.value);
const isConversationTransitioning = computed(
  () => chatStore.activeConversation !== null && !isShowingConversation.value,
);
const messages = computed(() => chatStore.activeConversation?.messages ?? []);
const queuedMessages = computed(() => chatStore.activeConversation?.queued_messages ?? []);

// User messages may end in annotations and a context block; show the text, then render the
// annotations as quotes and the block as chips.
const userMessageParts = computed(() => {
  const parts = new Map<string, ExtractedChatContext & { annotations: ChatAnnotation[] }>();
  for (const msg of messages.value) {
    if (msg.role !== "user") continue;
    const context = extractChatContext(msg.content);
    const annotated = extractChatAnnotations(context.text);
    parts.set(msg.id, { text: annotated.text, items: context.items, annotations: annotated.annotations });
  }
  return parts;
});

function messageText(msg: Message): string {
  const text = userMessageParts.value.get(msg.id)?.text ?? msg.content;
  return msg.role === "user" ? splitAttachmentBlocks(text).text : text;
}

function messageAttachmentNames(msg: Message): string[] {
  if (msg.attachmentNames && msg.attachmentNames.length > 0) return msg.attachmentNames;
  if (msg.role !== "user") return [];
  return splitAttachmentBlocks(msg.content).blocks.map((block) => block.name);
}

function messageContextItems(msg: Message): ChatContextItem[] {
  return userMessageParts.value.get(msg.id)?.items ?? [];
}

function messageAnnotations(msg: Message): ChatAnnotation[] {
  return userMessageParts.value.get(msg.id)?.annotations ?? [];
}

function addAnnotation(annotation: ChatAnnotation): void {
  annotations.value = [...annotations.value, annotation];
  focusInputWhenReady();
}

const answeredClarify = reactive<Set<string>>(new Set());

function clarifyFor(msg: Message): ClarifyQuestion[] | null {
  if (msg.role !== "assistant") return null;
  return extractClarifyBlock(msg.content);
}

function handleClarifySubmit(
  msgId: string,
  questions: ClarifyQuestion[],
  answers: ClarifyAnswer[],
): void {
  if (answeredClarify.has(msgId)) return;
  if (!selectedCredentialId.value || !selectedModel.value) return;
  answeredClarify.add(msgId);
  if (!isThisConvStreaming.value) void followMessages(true);
  const serialized = serializeAnswers(questions, answers);
  void chatStore.sendMessage(
    props.conversationId,
    serialized,
    selectedCredentialId.value,
    selectedModel.value,
  );
}
const conversationTitle = computed(() =>
  chatStore.activeConversation?.title ?? "",
);
const canSendMessage = computed(() => isShowingConversation.value && !isConversationTransitioning.value);
const streamState = computed(() => chatStore.getStreamState(props.conversationId));
const isThisConvStreaming = computed(() => streamState.value.isStreaming);
const thinkingWord = useThinkingWord(computed(() => isThisConvStreaming.value && !streamState.value.content));
const liveDraft = computed((): string => visibleDraft(streamState.value.draft));
const draftTokens = computed(() => estimateTokens(input.value));
const contextUsageForBadge = computed(() => {
  const live = streamState.value.contextUsage;
  if (live) return live;
  return chatStore.contextUsageByConv[props.conversationId] ?? null;
});
const interactiveVoiceOpen = ref(false);
const interactiveVoiceTooltip =
  "Hands-free voice mode — speak, hear replies, and keep talking without typing";
const speechInputTooltip = computed((): string => {
  if (isFixingTranscription.value) return "Cleaning up dictated text…";
  if (isListening.value) return "Stop dictation";
  return "Dictate into the message box with your microphone";
});
const canFocusInput = computed(
  () =>
    canSendMessage.value &&
    !isLoadingModels.value &&
    !modelsLoadFailed.value &&
    // Never steal focus into the chat textarea while the full-screen voice
    // overlay is open; on mobile that pops up the on-screen keyboard.
    !interactiveVoiceOpen.value &&
    Boolean(selectedCredentialId.value) &&
    Boolean(selectedModel.value),
);
const chatScrollbarThumbStyle = computed(() => ({
  height: `${chatScrollbarThumbHeight.value}px`,
  transform: `translateY(${chatScrollbarThumbTop.value}px)`,
}));
const chatScrollbarAriaValueNow = computed(() => {
  const trackHeight = chatScrollbarTrackRef.value?.clientHeight ?? 0;
  const maxThumbTop = Math.max(trackHeight - chatScrollbarThumbHeight.value, 0);
  if (maxThumbTop <= 0) return 0;
  return Math.round((chatScrollbarThumbTop.value / maxThumbTop) * 100);
});

watch(
  () => props.conversationId,
  (id) => {
    void loadConversationForRoute(id);
    contextItems.value = [];
    annotations.value = [];
    cancelMessageEdit();
    applyShowcaseDraft();
    applyContextDraft();
    focusInputWhenReady();
  },
);

// A conversation opens at its latest message, an empty one at the top of its quick prompts.
watch(
  () => chatStore.activeConversation?.id,
  (id) => {
    if (id) void openMessages();
  },
);

watch(messages, () => {
  void followMessages();
  nextTick(updateMessageScrollbar);
});

watch(
  () => [
    streamState.value.content,
    streamState.value.draft,
    streamState.value.progress,
    streamState.value.toolCalls.map((call) => call.browser && (call.browser.question?.id ?? "open")).join(),
  ],
  () => {
    if (!isThisConvStreaming.value) return;
    void followMessages();
    nextTick(updateMessageScrollbar);
  },
);

// The count in the header follows a browser that begins or stops waiting for the user.
watch(
  () => streamState.value.toolCalls.filter(isBrowserPaused).map((call) => call.browser?.question?.id).join(),
  refreshLiveActivity,
);

watch(
  () => streamState.value.error,
  () => {
    void followMessages();
    nextTick(updateMessageScrollbar);
  },
);

watch(qpEditingIndex, (index) => {
  if (index === null) return;
  nextTick(() => {
    (chatRootRef.value?.querySelector("[data-qp-edit]") as HTMLInputElement | null)?.focus();
  });
});

watch(
  canFocusInput,
  (canFocus) => {
    if (canFocus) {
      focusInputWhenReady();
    }
  },
);

watch(
  () => chatStore.activeConversation?.id,
  () => {
    focusInputWhenReady();
  },
);

watch(selectedModel, () => {
  void _maybeLoadContextSummary();
});

function onMessagesScroll(): void {
  onFollowScroll();
  updateMessageScrollbar();
}

function updateMessageScrollbar(): void {
  const scrollElement = messagesScrollRef.value;
  if (!scrollElement) return;

  const metrics = getMessageScrollbarMetrics();
  if (!metrics) return;

  const rawThumbHeight = metrics.maxScrollTop > 0
    ? (metrics.viewportHeight / scrollElement.scrollHeight) * metrics.trackHeight
    : metrics.trackHeight;
  const thumbHeight = metrics.trackHeight > 0
    ? Math.max(44, Math.min(metrics.trackHeight, rawThumbHeight))
    : 0;
  const maxThumbTop = Math.max(metrics.trackHeight - thumbHeight, 0);
  const thumbTop = metrics.maxScrollTop > 0
    ? (scrollElement.scrollTop / metrics.maxScrollTop) * maxThumbTop
    : 0;

  chatScrollbarThumbHeight.value = Math.round(thumbHeight);
  chatScrollbarThumbTop.value = Math.round(thumbTop);
}

function getMessageScrollbarMetrics(): {
  maxScrollTop: number;
  trackHeight: number;
  viewportHeight: number;
} | null {
  const scrollElement = messagesScrollRef.value;
  if (!scrollElement) return null;

  const viewportHeight = scrollElement.clientHeight;
  const trackHeight = chatScrollbarTrackRef.value?.clientHeight
    ?? Math.max(viewportHeight - CHAT_SCROLLBAR_VERTICAL_INSET_PX * 2, 0);
  return {
    maxScrollTop: Math.max(scrollElement.scrollHeight - viewportHeight, 0),
    trackHeight,
    viewportHeight,
  };
}

function scrollMessagesFromThumbTop(thumbTop: number): void {
  const scrollElement = messagesScrollRef.value;
  const metrics = getMessageScrollbarMetrics();
  if (!scrollElement || !metrics) return;

  const maxThumbTop = Math.max(metrics.trackHeight - chatScrollbarThumbHeight.value, 0);
  const clampedThumbTop = Math.min(Math.max(thumbTop, 0), maxThumbTop);
  scrollElement.scrollTop = maxThumbTop > 0
    ? (clampedThumbTop / maxThumbTop) * metrics.maxScrollTop
    : 0;
  updateMessageScrollbar();
}

function handleChatScrollbarTrackPointerDown(event: PointerEvent): void {
  const trackElement = chatScrollbarTrackRef.value;
  if (!trackElement) return;
  event.preventDefault();
  const trackTop = trackElement.getBoundingClientRect().top;
  const targetThumbTop = event.clientY - trackTop - chatScrollbarThumbHeight.value / 2;
  scrollMessagesFromThumbTop(targetThumbTop);
}

function handleChatScrollbarThumbPointerDown(event: PointerEvent): void {
  event.preventDefault();
  isDraggingChatScrollbar.value = true;
  chatScrollbarDragStartY = event.clientY;
  chatScrollbarDragStartScrollTop = messagesScrollRef.value?.scrollTop ?? 0;
  window.addEventListener("pointermove", handleChatScrollbarPointerMove);
  window.addEventListener("pointerup", handleChatScrollbarPointerUp);
}

function handleChatScrollbarPointerMove(event: PointerEvent): void {
  if (!isDraggingChatScrollbar.value) return;
  event.preventDefault();
  const scrollElement = messagesScrollRef.value;
  const metrics = getMessageScrollbarMetrics();
  if (!scrollElement || !metrics) return;

  const maxThumbTop = Math.max(metrics.trackHeight - chatScrollbarThumbHeight.value, 0);
  if (maxThumbTop <= 0) return;
  const deltaY = event.clientY - chatScrollbarDragStartY;
  scrollElement.scrollTop = chatScrollbarDragStartScrollTop
    + (deltaY / maxThumbTop) * metrics.maxScrollTop;
  updateMessageScrollbar();
}

function handleChatScrollbarPointerUp(): void {
  isDraggingChatScrollbar.value = false;
  window.removeEventListener("pointermove", handleChatScrollbarPointerMove);
  window.removeEventListener("pointerup", handleChatScrollbarPointerUp);
}

function focusInputWhenReady(): void {
  nextTick(() => {
    if (!canFocusInput.value) return;
    // Do not steal focus from sidebar rename/edit fields (or any other input).
    // Credential/model bootstrap flips canFocusInput after New Chat and would
    // otherwise blur an in-progress list rename and cancel the edit.
    const active = document.activeElement;
    if (
      active instanceof HTMLElement &&
      active !== chatInputRef.value &&
      (active.tagName === "INPUT" ||
        active.tagName === "TEXTAREA" ||
        active.isContentEditable)
    ) {
      return;
    }
    chatInputRef.value?.focus();
  });
}

function resizeChatInput(): void {
  const textarea = chatInputRef.value;
  if (!textarea) return;
  textarea.style.height = "auto";
  textarea.style.height = `${textarea.scrollHeight}px`;
}

function resetChatInputHeight(): void {
  nextTick(() => {
    const textarea = chatInputRef.value;
    if (!textarea) return;
    textarea.style.height = "auto";
  });
}

function applyShowcaseDraft(): void {
  const draft = consumeShowcaseChatDraft();
  if (!draft) return;
  input.value = draft;
  nextTick(resizeChatInput);
  focusInputWhenReady();
}

function applyContextDraft(): void {
  const items = consumeChatContextDraft();
  if (items.length === 0) return;
  contextItems.value = items;
  focusInputWhenReady();
}

function removeContextItem(index: number): void {
  contextItems.value = contextItems.value.filter((_, itemIndex) => itemIndex !== index);
  focusInputWhenReady();
}

let _credentialsReady = false;

async function loadConversationForRoute(id: string): Promise<void> {
  if (!UUID_PATTERN.test(id)) {
    await router.replace("/chats");
    return;
  }

  const result = await chatStore.loadConversation(id);
  if (result === "not_found" && props.conversationId === id) {
    await router.replace("/chats");
    return;
  }
  if (result === "loaded" && _credentialsReady) {
    _applyConversationSession();
  }
}

useTabReturn({
  list: () => ({ hold: holdMessages, release: releaseMessages }),
  thread: () => chatStore.activeConversation?.id ?? null,
  messages: () => messages.value,
  sending: () => chatStore.isSendingMessage,
  refresh: async () => {
    const id = props.conversationId;
    const result = await chatStore.refreshConversation(id);
    if (result === "not_found" && props.conversationId === id) await router.replace("/chats");
  },
});

onMounted(() => {
  void loadConversationForRoute(props.conversationId);
  void loadCredentials();
  void chatStore.loadQuickPrompts();
  window.addEventListener(SHOWCASE_CHAT_DRAFT_EVENT, applyShowcaseDraft);
  window.addEventListener(CHAT_CONTEXT_DRAFT_EVENT, applyContextDraft);
  window.addEventListener("resize", updateMessageScrollbar);
  if (typeof ResizeObserver !== "undefined" && messagesScrollRef.value) {
    messagesResizeObserver = new ResizeObserver(updateMessageScrollbar);
    messagesResizeObserver.observe(messagesScrollRef.value);
  }
  applyShowcaseDraft();
  applyContextDraft();
  focusInputWhenReady();
  nextTick(updateMessageScrollbar);
});

function handleMarkdownImageClick(event: MouseEvent): void {
  const target = event.target as HTMLElement;
  if (target.tagName === "IMG") {
    const src = (target as HTMLImageElement).src;
    openImageLightbox(src, [src]);
  }
}

function setWorkflowPreviewSelection(
  workflowId: string,
  node: Record<string, unknown> | null,
): void {
  selectedWorkflowPreviewNodes.value = {
    ...selectedWorkflowPreviewNodes.value,
    [workflowId]: node,
  };
  if (node) {
    nextTick(() => {
      chatRootRef.value?.focus({ preventScroll: true });
    });
  }
}

function hasWorkflowPreviewSelection(workflow: WorkflowPreview): boolean {
  return !!selectedWorkflowPreviewNodes.value[workflow.id];
}

function hasOpenWorkflowPreviewPanel(): boolean {
  return Object.values(selectedWorkflowPreviewNodes.value).some(Boolean);
}

function closeWorkflowPreviewPanels(): void {
  selectedWorkflowPreviewNodes.value = {};
}

function handleChatKeydown(event: KeyboardEvent): void {
  if (!["Escape", "Esc"].includes(event.key)) return;
  if (!hasOpenWorkflowPreviewPanel()) return;
  event.preventDefault();
  event.stopPropagation();
  closeWorkflowPreviewPanels();
}

async function copyMessage(msg: Message): Promise<void> {
  if (!msg.content) return;
  try {
    await navigator.clipboard.writeText(messageText(msg));
    copiedMessageId.value = msg.id;
    if (copiedMessageIdTimeout) clearTimeout(copiedMessageIdTimeout);
    copiedMessageIdTimeout = setTimeout(() => {
      copiedMessageId.value = null;
    }, 1600);
  } catch {
    // ignore clipboard errors
  }
}

const editBlockedReason = computed((): string | null => {
  if (isThisConvStreaming.value) return "Wait for the reply to finish, or stop it, to send the edit.";
  if (!selectedCredentialId.value || !selectedModel.value || modelsLoadFailed.value) {
    return "Choose a model above to send the edit.";
  }
  return null;
});

function startMessageEdit(msg: Message): void {
  if (msg.role !== "user" || isThisConvStreaming.value) return;
  editingMessageId.value = msg.id;
  editError.value = null;
}

function cancelMessageEdit(): void {
  editingMessageId.value = null;
  editError.value = null;
}

async function saveMessageEdit(msg: Message, text: string): Promise<void> {
  const trimmed = text.trim();
  if (!trimmed && editableMessage(msg.content).annotations.length === 0) return;
  if (isSavingEdit.value || editBlockedReason.value) return;
  if (!selectedCredentialId.value || !selectedModel.value) return;
  isSavingEdit.value = true;
  editError.value = null;
  void followMessages(true);
  try {
    await chatStore.editMessage(
      props.conversationId,
      msg.id,
      editedMessageContent(msg.content, trimmed),
      selectedCredentialId.value,
      selectedModel.value,
      messageAttachmentNames(msg),
    );
    editingMessageId.value = null;
    focusInputWhenReady();
  } catch (error: unknown) {
    editError.value = getErrorDetail(error, "The edited message could not be sent.");
  } finally {
    isSavingEdit.value = false;
  }
}

const tts = useTextToSpeech();
const voiceStore = useVoiceStore();

async function readMessageAloud(msg: Message): Promise<void> {
  if (!tts.isConfigured.value) {
    voiceStore.requestVoiceSettings();
    return;
  }
  try {
    await tts.speak(msg.id, markdownToPlainText(messageText(msg)));
  } catch {
    // playback/synthesis failure is non-fatal; reset playback state
    tts.stop();
  }
}

function openInteractiveVoice(): void {
  if (!tts.isConfigured.value) {
    voiceStore.requestVoiceSettings();
    return;
  }
  // Drop focus from the chat textarea so the mobile keyboard does not stay up
  // behind the full-screen voice overlay.
  chatInputRef.value?.blur();
  interactiveVoiceOpen.value = true;
}

async function sendVoiceText(text: string): Promise<void> {
  if (!selectedCredentialId.value || !selectedModel.value) return;
  if (!isThisConvStreaming.value) void followMessages(true);
  await chatStore.sendMessage(
    props.conversationId,
    text,
    selectedCredentialId.value,
    selectedModel.value,
  );
}

async function runWorkflowFromCard(workflow: WorkflowPreview): Promise<void> {
  if (!selectedCredentialId.value || !selectedModel.value) return;
  if (!isThisConvStreaming.value) void followMessages(true);
  await chatStore.sendMessage(
    props.conversationId,
    `Run the "${workflow.name}" workflow now (id: ${workflow.id}).`,
    selectedCredentialId.value,
    selectedModel.value,
  );
}

const retryingTurn = ref(false);

async function retryFailedTurn(): Promise<void> {
  if (retryingTurn.value || !selectedCredentialId.value || !selectedModel.value) return;
  const lastUser = [...messages.value].reverse().find((message) => message.role === "user");
  if (!lastUser) return;
  retryingTurn.value = true;
  void followMessages(true);
  try {
    await chatStore.editMessage(
      props.conversationId,
      lastUser.id,
      lastUser.content,
      selectedCredentialId.value,
      selectedModel.value,
      messageAttachmentNames(lastUser),
    );
  } catch {
    // The failed turn's error stays in the thread when the resend is refused.
  } finally {
    retryingTurn.value = false;
  }
}

function openFilePicker(): void {
  fileInputRef.value?.click();
}

async function handleFileInputChange(event: Event): Promise<void> {
  const target = event.target as HTMLInputElement;
  const files = Array.from(target.files ?? []);
  target.value = "";
  await addFiles(files);
}

async function fixTranscriptionIfNeeded(): Promise<void> {
  const text = input.value.trim();
  if (!text || !selectedCredentialId.value || !selectedModel.value) return;

  isFixingTranscription.value = true;
  try {
    const response = await aiApi.fixTranscription({
      credentialId: selectedCredentialId.value,
      model: selectedModel.value,
      text,
    });
    input.value = response.fixed_text;
    nextTick(resizeChatInput);
  } catch {
    // keep original text
  } finally {
    isFixingTranscription.value = false;
  }
}

function _applyConversationSession(): void {
  const conv = chatStore.activeConversation;
  if (!conv || !credentials.value.length) return;
  void applySavedSelection({
    credentialId: conv.last_credential_id,
    model: conv.last_model,
  });
}

async function loadCredentials(): Promise<void> {
  await loadCredentialList();
  _credentialsReady = true;
  if (credentials.value.length === 0) return;
  if (chatStore.activeConversation) {
    _applyConversationSession();
    return;
  }
  await applySavedSelection();
}

async function _maybeLoadContextSummary(): Promise<void> {
  if (!selectedCredentialId.value || !selectedModel.value) return;
  await chatStore.loadContextSummary(
    props.conversationId,
    selectedCredentialId.value,
    selectedModel.value,
  );
}

function onCredentialSelect(value: string | undefined): void {
  void selectCredential(value);
}

function sendQuickPrompt(text: string): void {
  input.value = text;
  void send();
}

async function send(): Promise<void> {
  const text = input.value.trim();
  if (
    (!text && annotations.value.length === 0) ||
    !canSendMessage.value ||
    !selectedCredentialId.value ||
    !selectedModel.value ||
    modelsLoadFailed.value ||
    attachmentLoading.value
  ) {
    return;
  }
  input.value = "";
  resetChatInputHeight();
  const content = appendChatContext(appendChatAnnotations(text, annotations.value), contextItems.value);
  contextItems.value = [];
  annotations.value = [];
  // A message sent while a reply runs waits in the queue above the composer, so the reader stays.
  if (!isThisConvStreaming.value) void followMessages(true);
  const payloads = attachmentPayloads.value;
  clearAttachments();
  await chatStore.sendMessage(
    props.conversationId,
    content,
    selectedCredentialId.value,
    selectedModel.value,
    payloads,
  );
  focusInputWhenReady();
}

// Regenerate and the version switcher of the latest reply.
const regeneratingReply = ref(false);
const replyError = ref<string | null>(null);
const replyBlockedReason = computed((): string | null => {
  if (isThisConvStreaming.value) return "Wait for the reply to finish, or stop it.";
  if (!selectedCredentialId.value || !selectedModel.value || modelsLoadFailed.value) {
    return "Choose a model above first.";
  }
  return null;
});

async function regenerateReply(msg: Message): Promise<void> {
  if (regeneratingReply.value || replyBlockedReason.value) return;
  regeneratingReply.value = true;
  replyError.value = null;
  try {
    await chatStore.regenerateReply(
      props.conversationId,
      msg.id,
      selectedCredentialId.value,
      selectedModel.value,
    );
  } catch (error: unknown) {
    replyError.value = getErrorDetail(error, "The reply could not be regenerated.");
  } finally {
    regeneratingReply.value = false;
  }
}

async function selectReplyVersion(msg: Message, version: number): Promise<void> {
  replyError.value = null;
  try {
    await chatStore.selectReplyVersion(props.conversationId, msg.id, version);
  } catch (error: unknown) {
    replyError.value = getErrorDetail(error, "That version could not be shown.");
  }
}

// The next message, offered as grey text once a reply finishes: Tab takes it, Escape drops it.
const CHAT_INPUT_TEXT_CLASS = "px-3 sm:px-4 py-2 sm:py-3 text-sm leading-5 text-left";
const nextPrompt = useNextPromptSuggestion({
  conversationId: computed(() => props.conversationId),
  messages,
  streaming: isThisConvStreaming,
  blocked: computed(
    () =>
      Boolean(streamState.value.error) ||
      queuedMessages.value.length > 0 ||
      editingMessageId.value !== null ||
      interactiveVoiceOpen.value,
  ),
  input,
  credentialId: selectedCredentialId,
  model: selectedModel,
  suggest: chatApi.suggestNextPrompt,
});
const { ghost: nextPromptGhost, suggestion: nextPromptSuggestion } = nextPrompt;
// The field grows to show a whole suggestion, not only the lines the typed text needs.
const nextPromptHeight = ref<number | null>(null);

function acceptNextPrompt(): void {
  nextPrompt.accept();
  nextTick(() => {
    resizeChatInput();
    const textarea = chatInputRef.value;
    textarea?.focus();
    textarea?.setSelectionRange(input.value.length, input.value.length);
  });
}

function onKeydown(e: KeyboardEvent): void {
  if (nextPrompt.onKeydown(e)) {
    nextTick(resizeChatInput);
    return;
  }
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    send();
  }
}

function stopStreaming(): void {
  nextPrompt.skipNext();
  chatStore.cancelStreaming(props.conversationId);
  nextTick(() => {
    chatInputRef.value?.focus();
  });
}

onUnmounted(() => {
  window.removeEventListener(SHOWCASE_CHAT_DRAFT_EVENT, applyShowcaseDraft);
  window.removeEventListener(CHAT_CONTEXT_DRAFT_EVENT, applyContextDraft);
  window.removeEventListener("resize", updateMessageScrollbar);
  window.removeEventListener("pointermove", handleChatScrollbarPointerMove);
  window.removeEventListener("pointerup", handleChatScrollbarPointerUp);
  messagesResizeObserver?.disconnect();
  if (copiedMessageIdTimeout) clearTimeout(copiedMessageIdTimeout);
});
</script>

<template>
  <div
    ref="chatRootRef"
    class="flex flex-col h-full outline-none relative"
    tabindex="-1"
    @keydown.capture="handleChatKeydown"
    @keyup.capture="handleChatKeydown"
    @dragenter="handleDragEnter"
    @dragover="handleDragOver"
    @dragleave="handleDragLeave"
    @drop="handleDrop"
  >
    <Transition name="drag-overlay">
      <div
        v-if="isDraggingFile"
        class="absolute inset-0 z-30 flex items-center justify-center rounded-2xl border-2 border-dashed border-primary/60 bg-primary/5 pointer-events-none"
      >
        <div class="flex flex-col items-center gap-2 text-primary/70">
          <Paperclip class="w-10 h-10" />
          <p class="text-sm font-medium">
            Drop files to attach
          </p>
        </div>
      </div>
    </Transition>
    <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 sm:gap-4 p-3 sm:p-4 border-b border-border/50 shrink-0">
      <div class="flex items-center gap-2 min-w-0 sm:flex-1">
        <button
          v-if="!chatStore.isSidebarOpen"
          class="p-1.5 rounded-md hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
          title="Open chat list"
          @click="chatStore.toggleSidebar"
        >
          <ChevronRight class="w-4 h-4" />
        </button>
        <img
          src="/fav.svg"
          alt="Heym"
          class="block w-8 h-8 shrink-0 rounded-full"
        >
        <div class="min-w-0">
          <div
            v-if="isTitleLoading"
            class="mt-[8px] h-5 w-36 rounded-md bg-muted animate-pulse"
          />
          <h2
            v-else
            class="text-base sm:text-lg font-semibold truncate"
            :title="conversationTitle || undefined"
          >
            {{ conversationTitle || 'Chat' }}
          </h2>
          <div
            v-if="isTitleLoading"
            class="mt-1.5 h-3.5 w-48 rounded-md bg-muted/70 animate-pulse"
          />
          <p
            v-else
            class="text-xs sm:text-sm text-muted-foreground truncate"
          >
            Run workflows and ask questions
          </p>
        </div>
      </div>

      <div class="flex flex-col sm:flex-row gap-2 sm:gap-2 sm:flex-nowrap sm:items-end sm:shrink-0">
        <div class="grid grid-cols-2 gap-2 sm:flex sm:items-end sm:gap-2 flex-1 min-w-0">
          <div
            class="chat-select-wrap flex flex-col min-w-0 sm:max-w-[200px]"
            data-testid="chat-credential-selector"
          >
            <SearchableSelect
              id="chat-credential-select"
              :model-value="selectedCredentialId"
              :options="credentialOptions"
              placeholder="Select..."
              search-placeholder="Search credentials..."
              empty-text="No credentials found."
              select-class="min-h-[44px] sm:min-h-0 sm:h-9 md:h-9 rounded-lg border-input bg-background shadow-none"
              content-class="z-[60]"
              @update:model-value="onCredentialSelect"
            />
          </div>

          <div
            class="chat-select-wrap flex flex-col min-w-0 sm:max-w-[200px]"
            data-testid="chat-model-selector"
          >
            <SearchableSelect
              id="chat-model-select"
              :model-value="selectedModel"
              :options="modelOptions"
              :placeholder="modelSelectPlaceholder"
              search-placeholder="Search models..."
              empty-text="No models found."
              :disabled="!selectedCredentialId || isLoadingModels || modelsLoadFailed"
              select-class="min-h-[44px] sm:min-h-0 sm:h-9 md:h-9 rounded-lg border-input bg-background shadow-none"
              content-class="z-[60]"
              @update:model-value="selectedModel = $event ?? ''"
            />
          </div>
        </div>

        <p
          v-if="modelsLoadFailed"
          class="text-xs text-amber-600 dark:text-amber-400 sm:max-w-[220px]"
        >
          This credential's model list could not be loaded. Chat stays disabled until a model can be fetched.
        </p>
      </div>
    </div>

    <div class="chat-messages-region relative flex min-h-0 flex-1">
      <div
        id="chat-messages-scroll"
        ref="messagesScrollRef"
        class="chat-messages-scroll min-h-0 flex-1 overflow-y-auto py-4 pl-4 pr-8"
        @scroll="onMessagesScroll"
        @pointerdown.passive="onReaderInput"
        @keydown.passive="onReaderInput"
      >
        <div
          ref="messagesContentRef"
          class="flex min-h-full flex-col gap-4"
        >
          <div
            v-if="isWelcomeShown"
            class="mx-auto flex flex-1 w-full flex-col items-center justify-center self-center px-4 py-6 gap-3 max-w-lg"
          >
            <Bot class="w-10 h-10 sm:w-12 sm:h-12 text-primary opacity-50" />
            <p class="text-xs sm:text-sm text-muted-foreground text-center max-w-[280px] sm:max-w-none">
              Ask to run a workflow, list workflows, or ask about your data.
            </p>
            <div class="w-full flex flex-col gap-1.5 mt-2">
              <div
                v-for="(prompt, index) in chatStore.quickPrompts"
                :key="index"
                class="group flex items-center gap-2 rounded-xl border border-border/40 bg-muted/30 hover:bg-muted/60 hover:border-border/60 transition-colors cursor-pointer px-3.5 py-2.5"
                @click="qpEditingIndex !== index && sendQuickPrompt(prompt)"
              >
                <template v-if="qpEditingIndex === index">
                  <input
                    v-model="qpEditingValue"
                    data-qp-edit
                    class="flex-1 text-sm bg-transparent border-0 outline-none"
                    @keydown="qpOnEditKeydown"
                    @blur="void qpCommitEdit()"
                    @click.stop
                  >
                </template>
                <template v-else>
                  <span class="flex-1 text-sm text-foreground/80 truncate">{{ prompt }}</span>
                  <button
                    type="button"
                    class="shrink-0 opacity-0 group-hover:opacity-100 transition-opacity p-0.5 rounded hover:bg-muted/80 text-muted-foreground hover:text-foreground"
                    title="Edit prompt"
                    @click.stop="qpStartEdit(index)"
                  >
                    <Pencil class="w-3.5 h-3.5" />
                  </button>
                </template>
              </div>
            </div>
          </div>
          <div
            v-for="(msg, msgIndex) in messages"
            :key="msg.id"
            :class="['flex gap-3', msg.role === 'user' ? 'justify-end' : 'justify-start']"
          >
            <img
              v-if="msg.role === 'assistant'"
              src="/fav.svg"
              alt="Heym"
              class="block w-7 h-7 shrink-0 mt-0.5"
            >

            <ChatMessageEditor
              v-if="msg.role === 'user' && editingMessageId === msg.id"
              :text="editableMessage(msg.content).text"
              :items="editableMessage(msg.content).items"
              :annotations="editableMessage(msg.content).annotations"
              :attachment-names="messageAttachmentNames(msg)"
              :sending="isSavingEdit"
              :error="editError"
              :blocked-reason="editBlockedReason"
              @save="(text: string) => saveMessageEdit(msg, text)"
              @cancel="cancelMessageEdit"
            />
            <!-- The bubble and, under it, its time and what can be done with it. -->
            <div
              v-else
              :class="[
                'group/message flex min-w-0 flex-col gap-1',
                bubbleWidths[msg.id]
                  ? 'max-w-full'
                  : msg.workflowPreview ? 'w-[min(92%,920px)] max-w-[920px]' : 'max-w-[88%] sm:max-w-[72%]',
                msg.role === 'user' ? 'items-end' : 'items-start',
              ]"
              :style="bubbleWidths[msg.id] ? { width: `${bubbleWidths[msg.id]}px` } : undefined"
            >
              <div
                :class="[
                  'relative min-w-0 max-w-full rounded-2xl px-4 py-2.5 text-sm leading-relaxed break-words',
                  msg.workflowPreview || bubbleWidths[msg.id] ? 'w-full' : '',
                  msg.role === 'user'
                    ? 'bg-primary text-primary-foreground rounded-tr-sm'
                    : 'bg-muted text-foreground rounded-tl-sm'
                ]"
                data-testid="chat-message-bubble"
              >
                <ChatBubbleResizer
                  :edge="msg.role === 'user' ? 'left' : 'right'"
                  @resize="(width: number | null) => setBubbleWidth(msg.id, width)"
                />
                <div
                  v-if="msg.role === 'assistant' && msg.tool_calls && msg.tool_calls.length > 0"
                  class="mb-2 flex flex-col gap-1.5"
                >
                  <template
                    v-for="tc in msg.tool_calls"
                    :key="tc.id"
                  >
                    <!-- eslint-disable vue/no-v-html -->
                    <div
                      v-if="tc.narration"
                      v-code-copy
                      class="chat-markdown my-1"
                      data-testid="chat-tool-narration"
                      v-html="renderMarkdown(tc.narration)"
                    />
                    <!-- eslint-enable vue/no-v-html -->
                    <ChatToolCall :tool-call="tc" />
                  </template>
                </div>
                <ChatAnnotationQuotes
                  v-if="messageAnnotations(msg).length > 0"
                  :class="messageText(msg).trim() ? 'mb-2' : ''"
                  :annotations="messageAnnotations(msg)"
                />
                <!-- eslint-disable vue/no-v-html -->
                <div
                  v-code-copy
                  class="chat-markdown"
                  data-annotatable
                  @click="handleMarkdownImageClick"
                  v-html="renderMarkdown(clarifyFor(msg) ? stripClarifyBlock(msg.content) : messageText(msg))"
                />
                <!-- eslint-enable vue/no-v-html -->
                <ChatContextChips
                  v-if="messageContextItems(msg).length > 0"
                  class="mt-2"
                  :items="messageContextItems(msg)"
                  variant="message"
                />
                <ClarifyCard
                  v-if="clarifyFor(msg)"
                  :questions="clarifyFor(msg)!"
                  :disabled="answeredClarify.has(msg.id)"
                  :past="msgIndex < messages.length - 1"
                  @submit="(answers: ClarifyAnswer[]) => handleClarifySubmit(msg.id, clarifyFor(msg)!, answers)"
                />
                <div
                  v-if="msg.images && msg.images.length > 0"
                  class="mt-2 flex flex-wrap gap-2"
                >
                  <img
                    v-for="(imgSrc, index) in msg.images"
                    :key="`${msg.id}-${index}`"
                    :src="imgSrc"
                    alt="Generated image"
                    class="max-h-48 max-w-full rounded-lg object-contain cursor-zoom-in border border-border/30 hover:border-border/60 transition-colors"
                    @click.stop="openImageLightbox(imgSrc, msg.images)"
                  >
                </div>
                <div
                  v-if="msg.workflowPreview"
                  class="mt-3 overflow-hidden rounded-xl border border-border/50 bg-background/70"
                >
                  <div class="flex flex-col gap-2 border-b border-border/50 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                    <div class="min-w-0">
                      <p class="truncate text-sm font-semibold">
                        {{ msg.workflowPreview.name }}
                      </p>
                      <p
                        v-if="msg.workflowPreview.description"
                        class="line-clamp-2 text-xs text-muted-foreground"
                      >
                        {{ msg.workflowPreview.description }}
                      </p>
                    </div>
                    <div class="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        class="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border/60 bg-primary px-2.5 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-50"
                        @click="runWorkflowFromCard(msg.workflowPreview)"
                      >
                        <Play class="h-3.5 w-3.5" />
                        Run
                      </button>
                      <a
                        :href="msg.workflowPreview.url"
                        target="_blank"
                        rel="noopener noreferrer"
                        class="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border/60 bg-background px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted"
                      >
                        <ExternalLink class="h-3.5 w-3.5" />
                        Open workflow
                      </a>
                    </div>
                  </div>
                  <div
                    :class="[
                      'min-h-0 w-full transition-[height] duration-200',
                      hasWorkflowPreviewSelection(msg.workflowPreview) ? 'h-[30rem] lg:h-64' : 'h-64',
                    ]"
                  >
                    <ReadonlyCanvasPreview
                      :nodes="msg.workflowPreview.nodes"
                      :edges="msg.workflowPreview.edges"
                      :flow-key="msg.workflowPreview.id"
                      :selected-node="selectedWorkflowPreviewNodes[msg.workflowPreview.id] ?? null"
                      empty-message="No workflow preview"
                      :show-mini-map="false"
                      :show-controls="false"
                      :max-zoom="1.1"
                      :background-gap="28"
                      :framed="false"
                      @update:selected-node="(node) => setWorkflowPreviewSelection(msg.workflowPreview!.id, node)"
                    />
                  </div>
                </div>
                <ChatEvalSuiteCards
                  v-if="msg.evalSuites?.length"
                  :suites="msg.evalSuites"
                />
                <div
                  v-if="messageAttachmentNames(msg).length > 0"
                  class="mt-1.5 flex flex-col gap-0.5 text-xs opacity-70"
                >
                  <div
                    v-for="(name, index) in messageAttachmentNames(msg)"
                    :key="index"
                    class="flex min-w-0 items-center gap-1"
                  >
                    <Paperclip class="w-3 h-3 shrink-0" />
                    <span class="truncate">{{ name }}</span>
                  </div>
                </div>
              </div>
              <!-- One line: the time, the actions, and on the latest reply Regenerate and its versions.
                   A question's line is mirrored, so its time stays under the bubble's right edge. -->
              <div
                :class="[
                  'flex flex-wrap items-center gap-x-1',
                  msg.role === 'user' ? 'justify-end' : 'justify-start',
                ]"
                data-testid="chat-message-footer"
              >
                <ChatMessageTime
                  :created-at="msg.created_at"
                  :replied-from="replyStartedAt(messages, msgIndex)"
                  :align="msg.role === 'user' ? 'end' : 'start'"
                />
                <ChatMessageActions
                  :class="msg.role === 'user' ? 'order-first' : ''"
                  :reading="tts.playingId.value === msg.id"
                  :copied="copiedMessageId === msg.id"
                  :editable="msg.role === 'user'"
                  :edit-blocked-reason="isThisConvStreaming ? 'Wait for the reply to finish to edit' : null"
                  @read="readMessageAloud(msg)"
                  @edit="startMessageEdit(msg)"
                  @copy="copyMessage(msg)"
                />
                <ChatReplyVersions
                  v-if="canRegenerate(messages, msgIndex) && !isThisConvStreaming"
                  :message="msg"
                  :blocked-reason="replyBlockedReason"
                  :busy="regeneratingReply"
                  @regenerate="regenerateReply(msg)"
                  @select="(version: number) => selectReplyVersion(msg, version)"
                />
              </div>
              <p
                v-if="replyError && msgIndex === messages.length - 1"
                class="text-xs text-destructive"
                role="alert"
              >
                {{ replyError }}
              </p>
            </div>

            <UserAvatar
              v-if="msg.role === 'user'"
              :user-id="authStore.user?.id"
              :name="authStore.user?.name"
              :email="authStore.user?.email"
              class="w-7 h-7 bg-muted mt-0.5 text-xs font-semibold text-muted-foreground"
            />
          </div>

          <div
            v-if="showsThinkingBubble(streamState, queuedMessages.length)"
            class="flex gap-3 justify-start"
          >
            <img
              src="/fav.svg"
              alt="Heym"
              class="block w-7 h-7 shrink-0 mt-0.5"
            >
            <div
              :class="[
                'min-w-0 rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm leading-relaxed bg-muted text-foreground break-words',
                streamState.workflowPreview
                  ? 'w-[min(92%,920px)] max-w-[920px]'
                  : streamState.toolCalls.some((call) => call.browser)
                    ? 'w-[min(92%,44rem)]'
                    : 'max-w-[88%] sm:max-w-[72%]',
              ]"
            >
              <div
                v-if="streamState.toolCalls.length > 0"
                class="mb-3 flex flex-col gap-1.5"
              >
                <template
                  v-for="tc in streamState.toolCalls"
                  :key="tc.id"
                >
                  <!-- eslint-disable vue/no-v-html -->
                  <div
                    v-if="tc.narration"
                    v-code-copy
                    class="chat-markdown my-1"
                    data-testid="chat-tool-narration"
                    v-html="renderMarkdown(tc.narration)"
                  />
                  <!-- eslint-enable vue/no-v-html -->
                  <ChatToolCall :tool-call="tc" />
                  <ChatBrowserView
                    v-if="tc.browser && chatStore.activeConversation"
                    :view="tc.browser"
                    :frame-url="chatApi.browserFrameUrl(chatStore.activeConversation.id, tc.browser.runId)"
                    :live="isBrowserLive(tc)"
                    :can-decide="tc.browser.question?.userId === authStore.user?.id"
                    :decide="(decision) => chatApi.decideBrowserSend(chatStore.activeConversation!.id, decision)"
                    :change-auto-approve="tc.browser.autoApprove?.userId === authStore.user?.id
                      ? (enabled) => chatApi.setBrowserAutoApprove(chatStore.activeConversation!.id, tc.browser!.runId, enabled)
                      : undefined"
                  />
                </template>
              </div>
              <!-- eslint-disable vue/no-v-html -->
              <div
                v-if="streamState.content"
                v-code-copy
                class="chat-markdown"
                @click="handleMarkdownImageClick"
                v-html="renderMarkdown(streamState.content)"
              />
              <div
                v-else-if="liveDraft"
                v-code-copy
                class="chat-markdown"
                data-testid="chat-stream-draft"
                v-html="renderMarkdown(liveDraft)"
              />
              <!-- eslint-enable vue/no-v-html -->
              <div
                v-if="!streamState.content && streamState.images.length === 0 && (!liveDraft || streamState.progress) && !streamState.toolCalls.some(isBrowserPaused)"
                class="flex items-center gap-2 text-muted-foreground"
              >
                <span
                  v-if="streamState.progress"
                  class="min-w-0 truncate"
                  data-testid="chat-stream-progress"
                >{{ streamState.progress }}...</span>
                <span v-else-if="streamState.toolCalls.length > 0">Preparing response...</span>
                <Transition
                  v-else
                  mode="out-in"
                  enter-active-class="transition duration-200 ease-out"
                  enter-from-class="opacity-0 translate-y-0.5"
                  leave-active-class="transition duration-150 ease-in"
                  leave-to-class="opacity-0 -translate-y-0.5"
                >
                  <span
                    :key="thinkingWord"
                    class="inline-block"
                    data-testid="chat-thinking-word"
                  >{{ thinkingWord }}...</span>
                </Transition>
              </div>
              <div
                v-if="streamState.images.length > 0"
                class="mt-2 flex flex-wrap gap-2"
              >
                <img
                  v-for="(imgSrc, index) in streamState.images"
                  :key="`streaming-${index}`"
                  :src="imgSrc"
                  alt="Generated image"
                  class="max-h-48 max-w-full rounded-lg object-contain cursor-zoom-in border border-border/30 hover:border-border/60 transition-colors"
                  @click.stop="openImageLightbox(imgSrc, streamState.images)"
                >
              </div>
              <ChatEvalSuiteCards
                v-if="streamState.evalSuites.length"
                :suites="streamState.evalSuites"
              />
              <div
                v-if="streamState.workflowPreview"
                class="mt-3 overflow-hidden rounded-xl border border-border/50 bg-background/70"
              >
                <div class="flex flex-col gap-2 border-b border-border/50 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                  <div class="min-w-0">
                    <p class="truncate text-sm font-semibold">
                      {{ streamState.workflowPreview.name }}
                    </p>
                    <p
                      v-if="streamState.workflowPreview.description"
                      class="line-clamp-2 text-xs text-muted-foreground"
                    >
                      {{ streamState.workflowPreview.description }}
                    </p>
                  </div>
                  <a
                    :href="streamState.workflowPreview.url"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="inline-flex h-8 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-border/60 bg-background px-2.5 text-xs font-medium text-foreground transition-colors hover:bg-muted"
                  >
                    <ExternalLink class="h-3.5 w-3.5" />
                    Open workflow
                  </a>
                </div>
                <div
                  :class="[
                    'min-h-0 w-full transition-[height] duration-200',
                    hasWorkflowPreviewSelection(streamState.workflowPreview) ? 'h-[30rem] lg:h-64' : 'h-64',
                  ]"
                >
                  <ReadonlyCanvasPreview
                    :nodes="streamState.workflowPreview.nodes"
                    :edges="streamState.workflowPreview.edges"
                    :flow-key="streamState.workflowPreview.id"
                    :selected-node="selectedWorkflowPreviewNodes[streamState.workflowPreview.id] ?? null"
                    empty-message="No workflow preview"
                    :show-mini-map="false"
                    :show-controls="false"
                    :max-zoom="1.1"
                    :background-gap="28"
                    :framed="false"
                    @update:selected-node="(node) => setWorkflowPreviewSelection(streamState.workflowPreview!.id, node)"
                  />
                </div>
              </div>
            </div>
          </div>

          <div
            v-if="streamState.error"
            class="flex gap-3 justify-start"
          >
            <div class="w-7 h-7 rounded-full bg-destructive/10 flex items-center justify-center shrink-0 mt-0.5">
              <TriangleAlert class="w-4 h-4 text-destructive" />
            </div>
            <div class="max-w-[72%] rounded-2xl rounded-tl-sm border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-sm leading-relaxed text-destructive break-words">
              <p class="font-medium">
                Chat error
              </p>
              <p class="mt-1 whitespace-pre-wrap">
                {{ streamState.error }}
              </p>
              <Button
                variant="outline"
                size="sm"
                class="mt-3 text-foreground"
                :loading="retryingTurn"
                data-testid="chat-error-retry"
                @click="retryFailedTurn"
              >
                Retry
              </Button>
            </div>
          </div>
        </div>
      </div>
      <ChatScrollDownButton
        :visible="scrolledAway"
        :fresh="newMessagesBelow"
        @click="scrollToLatest"
      />
      <div
        ref="chatScrollbarTrackRef"
        class="chat-scrollbar-track"
        :class="{ 'chat-scrollbar-track--dragging': isDraggingChatScrollbar }"
        role="scrollbar"
        aria-controls="chat-messages-scroll"
        aria-orientation="vertical"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="chatScrollbarAriaValueNow"
        @pointerdown="handleChatScrollbarTrackPointerDown"
      >
        <div
          class="chat-scrollbar-thumb"
          :style="chatScrollbarThumbStyle"
          @pointerdown.stop="handleChatScrollbarThumbPointerDown"
        />
      </div>
    </div>

    <ChatAnnotateLayer
      :root="messagesScrollRef"
      :disabled="!canSendMessage"
      @add="addAnnotation"
    />

    <ImageLightbox
      :src="imageLightboxSrc"
      :srcs="imageLightboxSrcs"
      alt="Generated image"
      @update:src="imageLightboxSrc = $event"
      @close="closeImageLightbox"
    />

    <InteractiveVoiceMode
      :open="interactiveVoiceOpen"
      :messages="messages"
      :is-streaming="isThisConvStreaming"
      :on-send="sendVoiceText"
      @close="interactiveVoiceOpen = false"
    />

    <div class="chat-input-area shrink-0 px-2 sm:px-4 pt-3 sm:pt-4 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
      <input
        ref="fileInputRef"
        type="file"
        multiple
        class="hidden"
        @change="handleFileInputChange"
      >
      <div
        v-if="queuedMessages.length > 0 || attachedFiles.length > 0 || attachmentErrors.length > 0 || contextItems.length > 0 || annotations.length > 0"
        class="mb-1.5 flex flex-col gap-1.5 px-1"
      >
        <ChatMessageQueue
          v-if="queuedMessages.length > 0"
          :key="conversationId"
          :conversation-id="conversationId"
          :messages="queuedMessages"
        />

        <ChatAnnotationTray
          v-model="annotations"
          @edited="focusInputWhenReady"
        />

        <ChatContextChips
          v-if="contextItems.length > 0"
          :items="contextItems"
          removable
          @remove="removeContextItem"
        />

        <ChatAttachmentChips
          class="items-end"
          :files="attachedFiles"
          :errors="attachmentErrors"
          @remove="removeAttachment"
          @dismiss-errors="dismissAttachmentErrors"
        />
      </div>
      <!-- The text takes the whole width and scrolls by itself; the buttons keep their own row below it. -->
      <form
        class="flex flex-col rounded-2xl bg-muted/40 border border-border/40 pt-1 pb-1.5 sm:pb-2 focus-within:border-primary/30 focus-within:bg-muted/50 transition-colors"
        @submit.prevent="send"
      >
        <div class="relative flex min-w-0">
          <textarea
            ref="chatInputRef"
            v-model="input"
            rows="1"
            :placeholder="nextPromptGhost ? '' : 'Type a message...'"
            :aria-describedby="nextPromptGhost ? 'chat-next-prompt-hint' : undefined"
            :data-heym-inline-edit="nextPromptGhost ? '' : undefined"
            class="chat-input w-full min-w-0 min-h-[36px] sm:min-h-[44px] max-h-[180px] sm:max-h-[220px] resize-none bg-transparent border-0 px-3 sm:px-4 py-2 sm:py-3 text-sm text-left focus:outline-none focus:ring-0 disabled:opacity-50 touch-manipulation placeholder:text-muted-foreground leading-5"
            :style="nextPromptHeight ? { minHeight: `${nextPromptHeight}px` } : undefined"
            :disabled="!canSendMessage || !selectedCredentialId || !selectedModel || modelsLoadFailed"
            @keydown="onKeydown"
            @paste="handlePaste"
            @input="resizeChatInput"
          />
          <ChatPromptGhost
            :input="input"
            :ghost="nextPromptGhost"
            :suggestion="nextPromptSuggestion"
            hint-id="chat-next-prompt-hint"
            :text-class="CHAT_INPUT_TEXT_CLASS"
            @accept="acceptNextPrompt"
            @fit="(height: number | null) => (nextPromptHeight = height)"
          />
        </div>
        <div class="flex shrink-0 items-center gap-0.5 sm:gap-2 px-1.5 sm:px-2.5">
          <button
            type="button"
            class="shrink-0 h-7 w-7 sm:h-9 sm:w-9 min-h-7 min-w-7 sm:min-h-[36px] sm:min-w-[36px] rounded-lg sm:rounded-xl flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted/80 disabled:opacity-50 disabled:pointer-events-none touch-manipulation transition-colors"
            title="Attach files"
            aria-label="Attach files"
            @click="openFilePicker"
          >
            <Paperclip class="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          </button>
          <Tooltip
            :label="interactiveVoiceTooltip"
            side="top"
          >
            <span class="ml-auto inline-flex shrink-0">
              <button
                type="button"
                class="h-7 w-7 sm:h-9 sm:w-9 min-h-7 min-w-7 sm:min-h-[36px] sm:min-w-[36px] rounded-lg sm:rounded-xl flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted/80 disabled:opacity-50 disabled:pointer-events-none touch-manipulation transition-colors"
                :disabled="!canSendMessage || !selectedCredentialId || !selectedModel || modelsLoadFailed"
                aria-label="Hands-free voice mode"
                @click="openInteractiveVoice"
              >
                <AudioLines class="w-3.5 h-3.5 sm:w-4 sm:h-4" />
              </button>
            </span>
          </Tooltip>
          <Tooltip
            v-if="isSpeechSupported"
            :label="speechInputTooltip"
            side="top"
          >
            <span class="inline-flex shrink-0">
              <button
                type="button"
                class="h-7 w-7 sm:h-9 sm:w-9 min-h-7 min-w-7 sm:min-h-[36px] sm:min-w-[36px] rounded-lg sm:rounded-xl flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted/80 disabled:opacity-50 disabled:pointer-events-none touch-manipulation transition-colors"
                :disabled="!canSendMessage || isFixingTranscription || !selectedCredentialId || !selectedModel || modelsLoadFailed"
                :aria-label="speechInputTooltip"
                @click="toggleSpeechInput"
              >
                <Loader2
                  v-if="isFixingTranscription"
                  class="w-3.5 h-3.5 sm:w-4 sm:h-4 animate-spin"
                />
                <component
                  :is="isListening ? MicOff : Mic"
                  v-else
                  class="w-3.5 h-3.5 sm:w-4 sm:h-4"
                />
              </button>
            </span>
          </Tooltip>
          <ChatContextBadge
            :context-usage="contextUsageForBadge"
            :draft-tokens="draftTokens"
          />
          <Button
            type="submit"
            variant="gradient"
            size="icon"
            aria-label="Send message"
            :disabled="(!input.trim() && annotations.length === 0) || !canSendMessage || !selectedCredentialId || !selectedModel || modelsLoadFailed || attachmentLoading"
            class="shrink-0 !h-7 !w-7 sm:!h-9 sm:!w-9 !min-h-7 !min-w-7 sm:!min-h-[36px] sm:!min-w-[36px] rounded-lg sm:rounded-xl touch-manipulation"
          >
            <Send class="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          </Button>
          <Button
            v-if="isThisConvStreaming"
            type="button"
            variant="destructive"
            size="icon"
            aria-label="Stop response"
            class="shrink-0 !h-7 !w-7 sm:!h-9 sm:!w-9 !min-h-7 !min-w-7 sm:!min-h-[36px] sm:!min-w-[36px] rounded-lg sm:rounded-xl touch-manipulation"
            @click="stopStreaming"
          >
            <Square class="w-3.5 h-3.5 sm:w-4 sm:h-4" />
          </Button>
        </div>
      </form>
      <p
        v-if="credentialError"
        class="mt-2 text-xs text-destructive"
      >
        {{ credentialError }}
      </p>
    </div>
  </div>
</template>


<style scoped>
.chat-markdown :deep(p) {
  margin: 0.45em 0;
}

.chat-markdown :deep(p:first-child) {
  margin-top: 0;
}

.chat-markdown :deep(p:last-child) {
  margin-bottom: 0;
}

.chat-markdown :deep(ul),
.chat-markdown :deep(ol) {
  margin: 0.45em 0;
  padding-left: 1.25rem;
}

.chat-markdown {
  min-width: 0;
  overflow-wrap: anywhere;
}

.chat-markdown :deep(table) {
  border-collapse: collapse;
  display: block;
  margin: 0.65em 0;
  max-width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.chat-markdown :deep(th),
.chat-markdown :deep(td) {
  border: 1px solid hsl(var(--border) / 0.5);
  padding: 0.35em 0.6em;
  text-align: left;
  vertical-align: top;
}

.chat-markdown :deep(th) {
  background: hsl(var(--background) / 0.4);
  font-weight: 600;
  white-space: nowrap;
}

.chat-markdown :deep(blockquote) {
  border-left: 2px solid hsl(var(--border));
  margin: 0.6em 0;
  padding-left: 0.75rem;
  color: hsl(var(--muted-foreground));
}

.chat-markdown :deep(code) {
  background: hsl(var(--background) / 0.65);
  border-radius: 0.25rem;
  font-size: 0.875em;
  padding: 0.125em 0.35em;
}

.chat-markdown :deep(pre) {
  background: hsl(var(--background) / 0.75);
  border-radius: 0.5rem;
  margin: 0.65em 0;
  overflow-x: auto;
  padding: 0.75rem;
}

.chat-markdown :deep(pre code) {
  background: transparent;
  padding: 0;
}

/* The Copy button of a code block (v-code-copy). */
.chat-markdown :deep(.chat-code) {
  margin: 0.65em 0;
  position: relative;
}

.chat-markdown :deep(.chat-code pre) {
  margin: 0;
  padding-right: 2.75rem;
}

.chat-markdown :deep(.chat-code-copy) {
  align-items: center;
  background: hsl(var(--background));
  border: 1px solid hsl(var(--border) / 0.6);
  border-radius: 0.375rem;
  color: hsl(var(--muted-foreground));
  display: flex;
  height: 1.625rem;
  justify-content: center;
  position: absolute;
  right: 0.625rem;
  top: 0.625rem;
  transition: color 120ms ease;
  width: 1.625rem;
}

.chat-markdown :deep(.chat-code-copy:hover) {
  color: hsl(var(--foreground));
}

.chat-messages-scroll {
  scrollbar-width: none;
}

.chat-messages-scroll::-webkit-scrollbar {
  height: 0;
  width: 0;
}

.chat-scrollbar-track {
  background: hsl(var(--muted-foreground) / 0.12);
  border-radius: 999px;
  bottom: 0.75rem;
  cursor: pointer;
  touch-action: none;
  position: absolute;
  right: 0.5rem;
  top: 0.75rem;
  width: 0.5rem;
  z-index: 2;
}

.chat-scrollbar-thumb {
  background: hsl(var(--muted-foreground) / 0.45);
  border-radius: 999px;
  cursor: grab;
  min-height: 44px;
  transition: background-color 120ms ease;
  touch-action: none;
  width: 100%;
}

.chat-scrollbar-thumb:hover,
.chat-scrollbar-track--dragging .chat-scrollbar-thumb {
  background: hsl(var(--muted-foreground) / 0.62);
}

.chat-scrollbar-track--dragging,
.chat-scrollbar-track--dragging .chat-scrollbar-thumb {
  cursor: grabbing;
}

.chat-markdown :deep(a) {
  color: inherit;
  text-decoration: underline;
}

.chat-markdown :deep(img),
.chat-markdown :deep(video) {
  border: 1px solid hsl(var(--border) / 0.35);
  border-radius: 0.5rem;
  cursor: zoom-in;
  margin: 0.65rem 0;
  max-height: 12rem;
  max-width: 100%;
  object-fit: contain;
}

.drag-overlay-enter-active,
.drag-overlay-leave-active {
  transition: opacity 150ms ease;
}

.drag-overlay-enter-from,
.drag-overlay-leave-to {
  opacity: 0;
}
</style>
