import { computed, ref } from "vue";
import { defineStore } from "pinia";

import type { Conversation, ConversationDetail, ContextUsage, EvalSuitePreview, Message, QueuedMessage, ReplyVersionInfo, ToolCall, WorkflowPreview } from "@/types/chat";
import type { FileAttachmentPayload } from "@/services/api";
import { CHAT_ANNOTATIONS_HEADER } from "@/lib/chatAnnotations";
import { DRIVE_ATTACHMENT_MARKER } from "@/lib/chatAttachment";
import { CHAT_CONTEXT_HEADER } from "@/lib/chatContext";
import { messagesBeforeEdit } from "@/lib/chatMessageEdit";
import { applyChatLiveEvent, visibleDraft } from "@/lib/chatLive";
import { followStream, isProxyFailure, StreamLostError } from "@/lib/chatReconnect";
import { mergeEvalSuite } from "@/lib/evalSuitePreview";
import { withServerTimes } from "@/lib/messageTime";
import { withServerVersions } from "@/lib/replyVersions";
import { chatApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth";
import { useWidgetRevertsStore } from "@/stores/widgetReverts";
import { randomUUID } from "@/lib/uuid";

const DEFAULT_CONVERSATION_TITLE = "New Chat";
// A stopped regenerate is saved by the server just after the stop; read it back twice.
const REPLY_SYNC_DELAYS_MS = [800, 1700];

/** The list title shown the moment a message is sent, before the model answers. */
export function titleFromContent(content: string): string {
  const cutIndexes = [
    "\n\n[ATTACHED FILE:",
    DRIVE_ATTACHMENT_MARKER,
    `\n\n${CHAT_CONTEXT_HEADER}`,
    `\n\n${CHAT_ANNOTATIONS_HEADER}`,
  ]
    .map((marker) => content.indexOf(marker))
    .filter((index) => index !== -1);
  if (content.startsWith(CHAT_ANNOTATIONS_HEADER)) cutIndexes.push(0);
  const cutIdx = cutIndexes.length > 0 ? Math.min(...cutIndexes) : -1;
  const cleaned = (cutIdx !== -1 ? content.slice(0, cutIdx) : content).trim().replace(/^["'`“‘”’]+|["'`“‘”’]+$/g, "");
  if (!cleaned) return DEFAULT_CONVERSATION_TITLE;
  if (cleaned.length > 50) {
    const boundary = cleaned.indexOf(" ", 50);
    const cut = boundary !== -1 ? cleaned.slice(0, boundary) : cleaned.slice(0, 50);
    return `${cut.replace(/[.,:;!?]+$/, "")}...`;
  }
  return `${cleaned.replace(/[.,:;!?]+$/, "")}...`;
}
const SIDEBAR_OPEN_KEY = "heym-chat-sidebar-open";
const MOBILE_SIDEBAR_MEDIA_QUERY = "(max-width: 767px)";
const CHAT_CACHE_KEY_PREFIX = "heym-chat-cache";
const CHAT_CACHE_CRYPTO_CONTEXT = "heym-chat-cache-v1";

interface EncryptedChatCachePayload {
  v: 1;
  iv: string;
  data: string;
}

type ConversationLoadResult = "loaded" | "not_found" | "error";

/** A queued message's file names, in order; a server without the list sends only the first. */
function queuedAttachmentNames(queued: QueuedMessage | undefined): string[] {
  if (!queued) return [];
  if (queued.attachment_names && queued.attachment_names.length > 0) return queued.attachment_names;
  return queued.attachment_name ? [queued.attachment_name] : [];
}

function getInitialSidebarOpen(): boolean {
  if (typeof window === "undefined") return true;
  if (window.matchMedia(MOBILE_SIDEBAR_MEDIA_QUERY).matches) return false;
  return window.localStorage.getItem(SIDEBAR_OPEN_KEY) !== "false";
}

export const useChatStore = defineStore("chat", () => {
  const authStore = useAuthStore();
  // A turn that changes dashboard widgets offers to revert them on the Dashboard tab.
  const widgetReverts = useWidgetRevertsStore();
  const conversations = ref<Conversation[]>([]);
  const activeConversation = ref<ConversationDetail | null>(null);
  const isSidebarOpen = ref(getInitialSidebarOpen());
  const isLoadingConversations = ref(false);
  const isLoadingMessages = ref(false);
  /** A message is on its way to the server and not in the thread yet. */
  const isSendingMessage = ref(false);
  interface StreamState {
    messageId: string | null;
    content: string;
    images: string[];
    toolCalls: ToolCall[];
    contextUsage: ContextUsage | null;
    workflowPreview: WorkflowPreview | null;
    evalSuites: EvalSuitePreview[];
    error: string | null;
    isStreaming: boolean;
    /** The model's text while it writes, before it becomes the answer or a step's narration. */
    draft: string;
    draftRound: number;
    /** The tool call being written, e.g. the workflow and its nodes so far. */
    progress: string | null;
    /** The reply is saved and shown; the turn only waits for its end or for a queued message. */
    replySaved: boolean;
  }
  const EMPTY_STREAM_STATE: StreamState = Object.freeze({
    messageId: null,
    content: "",
    images: [],
    toolCalls: [],
    contextUsage: null,
    workflowPreview: null,
    evalSuites: [],
    error: null,
    isStreaming: false,
    draft: "",
    draftRound: 0,
    progress: null,
    replySaved: false,
  }) as StreamState;
  const streamStatesByConv = ref<Record<string, StreamState>>({});
  const contextUsageByConv = ref<Record<string, ContextUsage>>({});
  const activeControllersByConv = new Map<string, AbortController>();
  const quickPrompts = ref<string[]>([]);
  let latestConversationLoadId: string | null = null;
  const backgroundSubscribedConvIds = new Set<string>();
  const foregroundSubscribedConvIds = new Set<string>();
  const userCancelledConvIds = new Set<string>();
  // Regenerate: the reply being answered again, shown again if no new answer arrives.
  const regeneratingReplies = new Map<string, Message>();

  function getStreamState(conversationId: string | null | undefined): StreamState {
    if (!conversationId) return EMPTY_STREAM_STATE;
    return streamStatesByConv.value[conversationId] ?? EMPTY_STREAM_STATE;
  }

  function _setStreamState(conversationId: string, patch: Partial<StreamState>): void {
    const current = streamStatesByConv.value[conversationId] ?? {
      messageId: null,
      content: "",
      images: [],
      toolCalls: [],
      contextUsage: null,
      workflowPreview: null,
      evalSuites: [],
      error: null,
      isStreaming: false,
      draft: "",
      draftRound: 0,
      progress: null,
      replySaved: false,
    };
    streamStatesByConv.value = {
      ...streamStatesByConv.value,
      [conversationId]: { ...current, ...patch },
    };
  }

  function _clearStreamState(conversationId: string): void {
    if (!(conversationId in streamStatesByConv.value)) return;
    const next = { ...streamStatesByConv.value };
    delete next[conversationId];
    streamStatesByConv.value = next;
  }

  const sortedConversations = computed<Conversation[]>(() =>
    [...conversations.value].sort((a, b) => {
      if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    }),
  );

  function toggleSidebar(): void {
    setSidebarOpen(!isSidebarOpen.value);
  }

  function openSidebar(): void {
    setSidebarOpen(true);
  }

  function closeSidebar(): void {
    setSidebarOpen(false);
  }

  function setSidebarOpen(open: boolean): void {
    isSidebarOpen.value = open;
    if (typeof window !== "undefined") {
      window.localStorage.setItem(SIDEBAR_OPEN_KEY, String(isSidebarOpen.value));
    }
  }

  async function loadConversations(): Promise<void> {
    isLoadingConversations.value = true;
    try {
      conversations.value = await chatApi.listConversations();
      for (const conv of conversations.value) {
        if (conv.is_running && !backgroundSubscribedConvIds.has(conv.id)) {
          void _subscribeToBackgroundStream(conv.id);
        }
      }
    } finally {
      isLoadingConversations.value = false;
    }
  }

  async function _subscribeToBackgroundStream(conversationId: string): Promise<void> {
    if (backgroundSubscribedConvIds.has(conversationId)) return;
    backgroundSubscribedConvIds.add(conversationId);
    const controller = new AbortController();
    try {
      await followStream((opened) => chatApi.subscribeStream(
        conversationId,
        () => {},
        () => {
          backgroundSubscribedConvIds.delete(conversationId);
          _patchConversationFlag(conversationId, "is_running", false);
          const isActive = activeConversation.value?.id === conversationId;
          if (!isActive) {
            _patchConversationFlag(conversationId, "has_unread", true);
            _playDing();
          }
          _refreshConversationTimestamp(conversationId);
        },
        () => {
          backgroundSubscribedConvIds.delete(conversationId);
          _patchConversationFlag(conversationId, "is_running", false);
        },
        undefined, // onToolStart
        undefined, // onToolEnd
        undefined, // onToolOutput
        (title) => { _patchConversationTitle(conversationId, title); },
        undefined, // onWorkflowCreated
        undefined, // onCompressed
        undefined, // onContext
        undefined, // onAssistantDone
        undefined, // onQueuedMessageCreated
        undefined, // onQueuedMessageUpdated
        undefined, // onQueuedMessageDeleted
        undefined, // onQueueCleared
        undefined, // onQueuedMessageStarted
        undefined, // onEvalSuiteSaved
        controller.signal,
        undefined, // onLive
        (change) => {
          widgetReverts.receive(change);
        },
        opened,
      ), () => {}, controller.signal);
    } catch {
      backgroundSubscribedConvIds.delete(conversationId);
      _patchConversationFlag(conversationId, "is_running", false);
    }
  }

  async function loadConversation(id: string): Promise<ConversationLoadResult> {
    latestConversationLoadId = id;
    const existingConversation = activeConversation.value?.id === id ? activeConversation.value : null;
    isLoadingMessages.value = !existingConversation;
    try {
      if (!existingConversation) {
        const cached = await _readCachedConversation(id);
        if (latestConversationLoadId !== id) return "error";
        if (cached) {
          activeConversation.value = cached;
          isLoadingMessages.value = false;
        }
      }

      const fetched = await chatApi.getConversation(id);
      if (latestConversationLoadId !== id) return "error";
      const existingListTitle = conversations.value.find((c) => c.id === id)?.title;
      const reconciledFetched: ConversationDetail = _preserveTitleOverDefault(
        fetched,
        activeConversation.value?.id === id ? activeConversation.value.title : undefined,
        existingListTitle,
      );
      if (activeConversation.value?.id === id) {
        activeConversation.value = _mergeConversationDetails(
          activeConversation.value,
          reconciledFetched,
        );
      } else {
        activeConversation.value = reconciledFetched;
      }
      _patchConversation(reconciledFetched);
      void _writeCachedConversation(activeConversation.value);
      if (fetched.has_unread) {
        void markConversationRead(id);
      }
      if (
        fetched.is_running &&
        !foregroundSubscribedConvIds.has(id) &&
        !userCancelledConvIds.has(id)
      ) {
        void _subscribeToStream(id);
      }
      return "loaded";
    } catch (error) {
      const status = _getHttpStatus(error);
      if (status === 400 || status === 404 || status === 422) {
        conversations.value = conversations.value.filter((conversation) => conversation.id !== id);
        _removeCachedConversation(id);
        if (activeConversation.value?.id === id) {
          activeConversation.value = null;
        }
        return "not_found";
      }
      return "error";
    } finally {
      if (latestConversationLoadId === id) {
        isLoadingMessages.value = false;
      }
    }
  }

  /** Read the open conversation again, as when the reader comes back to the browser tab. */
  async function refreshConversation(id: string): Promise<ConversationLoadResult> {
    // A followed turn brings its own news, and while it regenerates, the server has the old reply.
    if (foregroundSubscribedConvIds.has(id)) return "loaded";
    const before = activeConversation.value?.messages.at(-1)?.id;
    const result = await loadConversation(id);
    const last = activeConversation.value?.messages.at(-1);
    // The reply a lost connection cut off here was finished on the server.
    if (
      result === "loaded" &&
      last?.role === "assistant" &&
      last.id !== before &&
      !getStreamState(id).isStreaming
    ) {
      _clearStreamState(id);
    }
    return result;
  }

  async function createConversation(title?: string): Promise<Conversation> {
    const conv = await chatApi.createConversation(title ? { title } : {});
    latestConversationLoadId = conv.id;
    if (!conversations.value.some((existing) => existing.id === conv.id)) {
      conversations.value = [conv, ...conversations.value];
    }
    const detail: ConversationDetail = {
      ...conv,
      last_credential_id: null,
      last_model: null,
      messages: [],
      queued_messages: [],
    };
    activeConversation.value = detail;
    void _writeCachedConversation(detail);
    return conv;
  }

  async function renameConversation(id: string, title: string): Promise<void> {
    const updated = await chatApi.updateConversation(id, { title });
    _patchConversation(updated);
    if (activeConversation.value?.id === id) {
      activeConversation.value = { ...activeConversation.value, title: updated.title };
    }
  }

  async function togglePin(id: string): Promise<void> {
    const conv = conversations.value.find((c) => c.id === id);
    if (!conv) return;
    const updated = await chatApi.updateConversation(id, { is_pinned: !conv.is_pinned });
    // Backend may return a stale "New Chat" title if the conversation is mid-stream
    // (the title commit happens at the end of _process_chat). Preserve the better
    // in-memory title in that case.
    const preserved: Conversation =
      updated.title === DEFAULT_CONVERSATION_TITLE && conv.title !== DEFAULT_CONVERSATION_TITLE
        ? { ...updated, title: conv.title }
        : updated;
    _patchConversation(preserved);
    if (activeConversation.value?.id === id && preserved.title !== updated.title) {
      activeConversation.value = { ...activeConversation.value, title: preserved.title };
    }
  }

  async function deleteConversation(id: string): Promise<void> {
    await chatApi.deleteConversation(id);
    conversations.value = conversations.value.filter((c) => c.id !== id);
    _removeCachedConversation(id);
    if (activeConversation.value?.id === id) {
      activeConversation.value = null;
    }
  }

  async function clearConversations(): Promise<void> {
    await chatApi.clearConversations();
    conversations.value = [];
    activeConversation.value = null;
    _clearCachedConversations();
  }

  async function sendMessage(
    conversationId: string,
    content: string,
    credentialId: string,
    model: string,
    attachments: FileAttachmentPayload[] = [],
  ): Promise<void> {
    if (!activeConversation.value || activeConversation.value.id !== conversationId) return;

    const isFirstMessage = activeConversation.value.messages.length === 0;
    const wasStreaming = getStreamState(conversationId).isStreaming;
    userCancelledConvIds.delete(conversationId);
    _noteMessageSent(conversationId, content, isFirstMessage);
    isSendingMessage.value = true;

    try {
      const response = await chatApi.sendMessage(conversationId, content, credentialId, model, attachments);
      if (response.status === "queued" && response.queued_message) {
        _upsertQueuedMessage(conversationId, response.queued_message);
        _patchConversationFlag(conversationId, "is_running", true);
        return;
      }
      if (!response.user_message) return;
      const displayMessage: Message = {
        ...response.user_message,
        content,
        ...(attachments.length > 0 ? { attachmentNames: attachments.map((item) => item.name) } : {}),
      };
      _appendMessageIfMissing(conversationId, displayMessage);

      if (isFirstMessage && activeConversation.value.title === DEFAULT_CONVERSATION_TITLE) {
        _patchConversationTitle(conversationId, titleFromContent(content));
      }

      _setStreamState(conversationId, {
        messageId: null,
        content: "",
        images: [],
        toolCalls: [],
        contextUsage: null,
        workflowPreview: null,
        evalSuites: [],
        error: null,
        isStreaming: true,
        replySaved: false,
      });
      _patchConversationFlag(conversationId, "is_running", true);
      void _subscribeToStream(conversationId);
    } catch {
      if (!wasStreaming) {
        _clearStreamState(conversationId);
      }
    } finally {
      isSendingMessage.value = false;
    }
  }

  /**
   * Edit an earlier user message and send it again with the chosen model. The server removes
   * the message and everything after it, keeps its attachment, and starts a new turn; the
   * thread rewinds to match. Throws when the server refuses, so the editor can say why.
   */
  async function editMessage(
    conversationId: string,
    messageId: string,
    content: string,
    credentialId: string,
    model: string,
    attachmentNames: string[] = [],
  ): Promise<void> {
    if (activeConversation.value?.id !== conversationId) return;
    if (getStreamState(conversationId).isStreaming) return;
    if (!messagesBeforeEdit(activeConversation.value.messages, messageId)) return;
    userCancelledConvIds.delete(conversationId);
    _refreshConversationTimestamp(conversationId);

    const response = await chatApi.sendMessage(
      conversationId,
      content,
      credentialId,
      model,
      [],
      messageId,
    );
    if (!response.user_message || activeConversation.value?.id !== conversationId) return;
    const kept = messagesBeforeEdit(activeConversation.value.messages, messageId) ?? [];
    const displayMessage: Message = {
      ...response.user_message,
      content,
      ...(attachmentNames.length > 0 ? { attachmentNames } : {}),
    };
    activeConversation.value = {
      ...activeConversation.value,
      messages: [...kept, displayMessage],
    };
    void _writeCachedConversation(activeConversation.value);
    _setStreamState(conversationId, _emptyStreamingPatch(true));
    _patchConversationFlag(conversationId, "is_running", true);
    void _subscribeToStream(conversationId);
  }

  /**
   * Answer the latest message again. The reply leaves the thread while the new answer streams
   * under its id; the earlier answer stays as a version. Throws when the server refuses.
   */
  async function regenerateReply(
    conversationId: string,
    messageId: string,
    credentialId: string,
    model: string,
  ): Promise<void> {
    const conversation = activeConversation.value;
    if (conversation?.id !== conversationId || getStreamState(conversationId).isStreaming) return;
    const reply = conversation.messages[conversation.messages.length - 1];
    if (!reply || reply.id !== messageId || reply.role !== "assistant") return;
    userCancelledConvIds.delete(conversationId);
    await chatApi.regenerateReply(conversationId, messageId, credentialId, model);
    if (activeConversation.value?.id !== conversationId) return;
    regeneratingReplies.set(conversationId, reply);
    activeConversation.value = {
      ...activeConversation.value,
      messages: activeConversation.value.messages.filter((message) => message.id !== messageId),
    };
    _refreshConversationTimestamp(conversationId);
    _setStreamState(conversationId, _emptyStreamingPatch(true));
    _patchConversationFlag(conversationId, "is_running", true);
    void _subscribeToStream(conversationId);
  }

  /** Show another version of the latest reply; the next message continues from it. */
  async function selectReplyVersion(
    conversationId: string,
    messageId: string,
    version: number,
  ): Promise<void> {
    if (getStreamState(conversationId).isStreaming) return;
    const shown = await chatApi.selectReplyVersion(conversationId, messageId, version);
    if (activeConversation.value?.id !== conversationId) return;
    activeConversation.value = {
      ...activeConversation.value,
      messages: activeConversation.value.messages.map((message) =>
        message.id === messageId ? shown : message,
      ),
    };
    void _writeCachedConversation(activeConversation.value);
  }

  /** A regenerate that saved no new answer shows the reply it had. */
  function _settleRegeneration(conversationId: string): void {
    const original = regeneratingReplies.get(conversationId);
    if (!original) return;
    regeneratingReplies.delete(conversationId);
    _appendMessageIfMissing(conversationId, original);
  }

  function _emptyStreamingPatch(isStreaming: boolean): Partial<StreamState> {
    return {
      messageId: null,
      content: "",
      images: [],
      toolCalls: [],
      contextUsage: null,
      workflowPreview: null,
      evalSuites: [],
      error: null,
      isStreaming,
      draft: "",
      draftRound: 0,
      progress: null,
      replySaved: false,
    };
  }

  function _appendMessageIfMissing(conversationId: string, message: Message): void {
    if (activeConversation.value?.id !== conversationId) return;
    if (activeConversation.value.messages.some((existing) => existing.id === message.id)) return;
    activeConversation.value = {
      ...activeConversation.value,
      messages: [...activeConversation.value.messages, message],
    };
    void _writeCachedConversation(activeConversation.value);
  }

  // `savedAt` is the time Heym stored the reply; the browser clock stands in when it is missing.
  // `reply` carries a regenerated reply's version and the actions the reply took.
  function _finalizeStreamingAssistant(
    conversationId: string,
    savedAt?: string,
    reply: ReplyVersionInfo = {},
  ): boolean {
    const final = getStreamState(conversationId);
    const hasContent =
      final.content.length > 0 ||
      final.images.length > 0 ||
      final.workflowPreview !== null ||
      final.evalSuites.length > 0 ||
      final.toolCalls.length > 0;
    if (hasContent) {
      _appendMessageIfMissing(conversationId, {
        id: final.messageId ?? randomUUID(),
        role: "assistant",
        content: final.content,
        ...(final.images.length > 0 ? { images: [...final.images] } : {}),
        ...(final.workflowPreview ? { workflowPreview: final.workflowPreview } : {}),
        ...(final.evalSuites.length > 0 ? { evalSuites: [...final.evalSuites] } : {}),
        ...(final.toolCalls.length > 0 ? { tool_calls: [...final.toolCalls] } : {}),
        created_at: savedAt ?? new Date().toISOString(),
        ...(reply.version ? { version: reply.version, version_count: reply.versionCount ?? reply.version } : {}),
        ...(reply.startedAt ? { reply_started_at: reply.startedAt } : {}),
        ...(reply.takenActions ? { taken_actions: reply.takenActions } : {}),
      });
    }
    return hasContent;
  }

  function _upsertQueuedMessage(conversationId: string, queuedMessage: QueuedMessage): void {
    if (activeConversation.value?.id !== conversationId) return;
    const existing = activeConversation.value.queued_messages ?? [];
    const next = existing.some((message) => message.id === queuedMessage.id)
      ? existing.map((message) => (message.id === queuedMessage.id ? queuedMessage : message))
      : [...existing, queuedMessage];
    activeConversation.value = { ...activeConversation.value, queued_messages: next };
    void _writeCachedConversation(activeConversation.value);
  }

  function _removeQueuedMessage(conversationId: string, queuedMessageId: string): void {
    if (activeConversation.value?.id !== conversationId) return;
    activeConversation.value = {
      ...activeConversation.value,
      queued_messages: (activeConversation.value.queued_messages ?? []).filter(
        (message) => message.id !== queuedMessageId,
      ),
    };
    void _writeCachedConversation(activeConversation.value);
  }

  function _clearQueuedMessages(conversationId: string): void {
    if (activeConversation.value?.id !== conversationId) return;
    activeConversation.value = { ...activeConversation.value, queued_messages: [] };
    void _writeCachedConversation(activeConversation.value);
  }

  async function _subscribeToStream(conversationId: string): Promise<void> {
    // Avoid double-subscribing for the same conversation. This prevents a
    // race where loadConversation sees a stale `fetched.is_running=true`
    // shortly after the stream has finished locally — without this guard,
    // the resulting re-subscription would reset streamingSteps/Content and
    // make the UI look empty until the backend returns its (immediate) done.
    if (foregroundSubscribedConvIds.has(conversationId)) return;
    foregroundSubscribedConvIds.add(conversationId);

    const controller = new AbortController();
    activeControllersByConv.set(conversationId, controller);

    _setStreamState(conversationId, _emptyStreamingPatch(true));

    try {
      await followStream((opened) => chatApi.subscribeStream(
        conversationId,
        (payload) => {
          const current = getStreamState(conversationId);
          _setStreamState(conversationId, {
            messageId: payload.messageId ?? current.messageId,
            content: current.content + payload.text,
            draft: "",
            progress: null,
          });
        },
        () => {
          const hasContent = _finalizeStreamingAssistant(conversationId);
          if (hasContent) regeneratingReplies.delete(conversationId);
          _settleRegeneration(conversationId);
          _clearStreamState(conversationId);
          _patchConversationFlag(conversationId, "is_running", false);
          if (activeConversation.value?.id !== conversationId) {
            _patchConversationFlag(conversationId, "has_unread", true);
          }
          _refreshConversationTimestamp(conversationId);
          if (hasContent) _playDing();
        },
        (message) => {
          const cleanMessage = message.trim() || "Dashboard chat failed";
          _setStreamState(conversationId, { error: cleanMessage, isStreaming: false });
          _patchConversationFlag(conversationId, "is_running", false);
          _settleRegeneration(conversationId);
        },
        (payload) => {
          const current = getStreamState(conversationId);
          const narration = visibleDraft(current.draft).trim();
          _setStreamState(conversationId, {
            messageId: payload.messageId ?? current.messageId,
            toolCalls: [
              ...current.toolCalls,
              {
                id: payload.id,
                name: payload.name,
                label: payload.label,
                args: payload.args,
                status: "running",
                ...(narration ? { narration } : {}),
              },
            ],
            draft: "",
            progress: null,
          });
        },
        (payload) => {
          const current = getStreamState(conversationId);
          _setStreamState(conversationId, {
            messageId: payload.messageId ?? current.messageId,
            toolCalls: current.toolCalls.map((tc) =>
              tc.id === payload.id
                ? {
                    ...tc,
                    response_summary: payload.response_summary,
                    elapsed_ms: payload.elapsed_ms,
                    status: payload.status,
                    progress: undefined,
                  }
                : tc,
            ),
          });
        },
        (images) => {
          const current = getStreamState(conversationId);
          _setStreamState(conversationId, { images: [...current.images, ...images] });
        },
        (title) => {
          _patchConversationTitle(conversationId, title);
        },
        (workflow, messageId) => {
          const current = getStreamState(conversationId);
          _setStreamState(conversationId, {
            messageId: messageId ?? current.messageId,
            workflowPreview: workflow,
          });
        },
        (payload) => {
          const current = getStreamState(conversationId);
          const synthetic: ToolCall = {
            id: `cmp_${Date.now()}`,
            name: "_context_compression",
            label: "Context compressed",
            args: { messages_compressed: payload.messages_compressed },
            response_summary: `~${Math.floor(payload.tokens_before / 1000)}k → ~${Math.floor(payload.tokens_after / 1000)}k tokens`,
            elapsed_ms: payload.elapsed_ms,
            status: "compressed",
          };
          _setStreamState(conversationId, {
            messageId: payload.messageId ?? current.messageId,
            toolCalls: [...current.toolCalls, synthetic],
          });
        },
        (payload) => {
          _setStreamState(conversationId, { contextUsage: payload });
          contextUsageByConv.value = { ...contextUsageByConv.value, [conversationId]: payload };
        },
        (payload) => {
          if (payload.cancelled) {
            const current = getStreamState(conversationId);
            _setStreamState(conversationId, {
              toolCalls: current.toolCalls.map((tool) => tool.status === "running"
                ? { ...tool, status: "cancelled", response_summary: "Cancelled" }
                : tool),
            });
          }
          const hasContent = _finalizeStreamingAssistant(
            conversationId,
            payload.createdAt,
            payload.reply,
          );
          if (hasContent) regeneratingReplies.delete(conversationId);
          _settleRegeneration(conversationId);
          _setStreamState(conversationId, { ..._emptyStreamingPatch(true), replySaved: hasContent });
          _refreshConversationTimestamp(conversationId);
          if (hasContent) _playDing();
        },
        (queuedMessage) => {
          _upsertQueuedMessage(conversationId, queuedMessage);
        },
        (queuedMessage) => {
          _upsertQueuedMessage(conversationId, queuedMessage);
        },
        (queuedMessageId) => {
          _removeQueuedMessage(conversationId, queuedMessageId);
        },
        () => {
          _clearQueuedMessages(conversationId);
        },
        (payload) => {
          const queued = activeConversation.value?.queued_messages.find(
            (message) => message.id === payload.queuedMessageId,
          );
          _removeQueuedMessage(conversationId, payload.queuedMessageId);
          const names = queuedAttachmentNames(queued);
          _appendMessageIfMissing(conversationId, {
            ...payload.userMessage,
            content: queued?.content ?? payload.userMessage.content,
            ...(names.length > 0 ? { attachmentNames: names } : {}),
          });
          _setStreamState(conversationId, _emptyStreamingPatch(true));
        },
        (suite, messageId) => {
          const current = getStreamState(conversationId);
          _setStreamState(conversationId, {
            messageId: messageId ?? current.messageId,
            evalSuites: mergeEvalSuite(current.evalSuites, suite),
          });
        },
        controller.signal,
        (event) => {
          const current = getStreamState(conversationId);
          const next = applyChatLiveEvent(current, event);
          _setStreamState(conversationId, {
            content: next.content,
            draft: next.draft,
            draftRound: next.draftRound,
            progress: next.progress,
            toolCalls: next.toolCalls,
          });
        },
        (change) => {
          widgetReverts.receive(change);
        },
        () => {
          opened();
          // The stream starts over, so nothing it already brought may show twice.
          _setStreamState(conversationId, _emptyStreamingPatch(true));
        },
      ), () => {
        _setStreamState(conversationId, { progress: "Reconnecting" });
      }, controller.signal);
    } catch {
      if (!controller.signal.aborted) {
        _setStreamState(conversationId, {
          error: "Dashboard chat failed",
          isStreaming: false,
        });
        _patchConversationFlag(conversationId, "is_running", false);
      }
      _settleRegeneration(conversationId);
    } finally {
      if (activeControllersByConv.get(conversationId) === controller) {
        foregroundSubscribedConvIds.delete(conversationId);
        activeControllersByConv.delete(conversationId);
      }
    }
  }

  async function markConversationRead(id: string): Promise<void> {
    _patchConversationFlag(id, "has_unread", false);
    await chatApi.markConversationRead(id);
  }

  async function loadQuickPrompts(): Promise<void> {
    try {
      quickPrompts.value = await chatApi.getQuickPrompts();
    } catch {
      // Keep empty; UI falls back to defaults
    }
  }

  async function saveQuickPrompts(prompts: string[]): Promise<void> {
    const saved = await chatApi.saveQuickPrompts(prompts);
    quickPrompts.value = saved;
  }

  async function loadContextSummary(
    conversationId: string,
    credentialId: string,
    model: string,
  ): Promise<void> {
    try {
      const usage = await chatApi.getContextSummary(conversationId, credentialId, model);
      contextUsageByConv.value = { ...contextUsageByConv.value, [conversationId]: usage };
    } catch {
      // best-effort; UI falls back to hiding the badge
    }
  }

  function cancelStreaming(conversationId: string): void {
    const controller = activeControllersByConv.get(conversationId);
    const regenerating = regeneratingReplies.get(conversationId);
    userCancelledConvIds.add(conversationId);
    controller?.abort();
    activeControllersByConv.delete(conversationId);
    foregroundSubscribedConvIds.delete(conversationId);
    const current = getStreamState(conversationId);
    _setStreamState(conversationId, {
      isStreaming: false,
      toolCalls: current.toolCalls.map((tc) =>
        tc.status === "running"
          ? { ...tc, status: "cancelled" as const, response_summary: "Cancelled" }
          : tc,
      ),
    });
    _clearQueuedMessages(conversationId);
    _patchConversationFlag(conversationId, "is_running", false);
    if (regenerating) {
      // Heym keeps what the stopped answer wrote as the reply's newest version.
      if (_finalizeStreamingAssistant(conversationId)) regeneratingReplies.delete(conversationId);
      _settleRegeneration(conversationId);
    }
    // Tell the backend to stop the running agent task, not just the local reader.
    void _stopOnServer(conversationId)
      .then(() => (regenerating ? _syncReply(conversationId, regenerating.id) : undefined))
      .catch(() => {});
  }

  /** Stop the turn; while the server restarts, ask again, or it would go on with the turn. */
  async function _stopOnServer(conversationId: string): Promise<void> {
    await followStream(async () => {
      if (!userCancelledConvIds.has(conversationId)) return;
      try {
        await chatApi.cancelStream(conversationId);
      } catch (error) {
        const status = _getHttpStatus(error);
        throw status === null || isProxyFailure(status) ? new StreamLostError() : error;
      }
    }, () => {}, new AbortController().signal);
  }

  /** Take a reply's stored copy, after a stopped regenerate saved what it had written. */
  async function _syncReply(conversationId: string, messageId: string): Promise<void> {
    for (const delayMs of REPLY_SYNC_DELAYS_MS) {
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      if (activeConversation.value?.id !== conversationId) return;
      if (getStreamState(conversationId).isStreaming) return;
      const fetched = await chatApi.getConversation(conversationId);
      const stored = fetched.messages.find((message) => message.id === messageId);
      if (!stored || activeConversation.value?.id !== conversationId) return;
      activeConversation.value = {
        ...activeConversation.value,
        messages: activeConversation.value.messages.map((message) =>
          message.id === messageId ? stored : message,
        ),
      };
      void _writeCachedConversation(activeConversation.value);
    }
  }

  async function updateQueuedMessage(
    conversationId: string,
    itemId: string,
    content: string,
  ): Promise<void> {
    const updated = await chatApi.updateQueuedMessage(conversationId, itemId, content);
    _upsertQueuedMessage(conversationId, updated);
  }

  async function deleteQueuedMessage(conversationId: string, itemId: string): Promise<void> {
    await chatApi.deleteQueuedMessage(conversationId, itemId);
    _removeQueuedMessage(conversationId, itemId);
  }

  async function sendQueuedMessageNow(conversationId: string, itemId: string): Promise<void> {
    await chatApi.sendQueuedMessageNow(conversationId, itemId);
    userCancelledConvIds.delete(conversationId);
    // Keep the current reader: it receives the cancelled partial reply, followed by
    // queued_message_started and the new answer, with no gap in the conversation.
    if (!foregroundSubscribedConvIds.has(conversationId) || !getStreamState(conversationId).isStreaming) {
      activeControllersByConv.get(conversationId)?.abort();
      activeControllersByConv.delete(conversationId);
      foregroundSubscribedConvIds.delete(conversationId);
      _patchConversationFlag(conversationId, "is_running", true);
      void _subscribeToStream(conversationId);
    }
  }

  function _patchConversation(updated: Conversation): void {
    conversations.value = conversations.value.map((c) => (c.id === updated.id ? updated : c));
  }

  function _patchConversationFlag(
    id: string,
    flag: "is_running" | "has_unread",
    value: boolean,
  ): void {
    conversations.value = conversations.value.map((c) =>
      c.id === id ? { ...c, [flag]: value } : c,
    );
  }

  function _playDing(): void {
    try {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.25, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
      osc.start(ctx.currentTime);
      osc.stop(ctx.currentTime + 0.4);
    } catch {
      // AudioContext unavailable — silent fail
    }
  }

  function _noteMessageSent(id: string, content: string, isFirstMessage: boolean): void {
    const current = conversations.value.find((item) => item.id === id);
    const untitled = !current || current.title === DEFAULT_CONVERSATION_TITLE;
    if (isFirstMessage && untitled) {
      _patchConversationTitle(id, titleFromContent(content));
      return;
    }
    _refreshConversationTimestamp(id);
  }

  function _patchConversationTitle(id: string, title: string): void {
    const updatedAt = new Date().toISOString();
    conversations.value = conversations.value.map((c) =>
      c.id === id ? { ...c, title, updated_at: updatedAt } : c,
    );
    if (activeConversation.value?.id === id) {
      activeConversation.value = {
        ...activeConversation.value,
        title,
        updated_at: updatedAt,
      };
      void _writeCachedConversation(activeConversation.value);
    }
  }

  function _preserveTitleOverDefault(
    fetched: ConversationDetail,
    activeTitle: string | undefined,
    listTitle: string | undefined,
  ): ConversationDetail {
    if (fetched.title !== DEFAULT_CONVERSATION_TITLE) return fetched;
    const candidate = [activeTitle, listTitle].find(
      (t): t is string => typeof t === "string" && t !== DEFAULT_CONVERSATION_TITLE,
    );
    return candidate ? { ...fetched, title: candidate } : fetched;
  }

  function _mergeConversationDetails(
    current: ConversationDetail,
    fetched: ConversationDetail,
  ): ConversationDetail {
    // A user message the server dropped and one the local copy has never seen mean the thread
    // was edited elsewhere; the server's history is the one to show.
    const currentIds = new Set(current.messages.map((message) => message.id));
    const fetchedIds = new Set(fetched.messages.map((message) => message.id));
    const editedElsewhere =
      current.messages.some((message) => message.role === "user" && !fetchedIds.has(message.id)) &&
      fetched.messages.some((message) => message.role === "user" && !currentIds.has(message.id));
    if (current.messages.length === 0 || editedElsewhere) {
      return { ...fetched, queued_messages: fetched.queued_messages ?? [] };
    }
    // The local copy keeps fields only the stream carried, but the saved times win.
    const local = withServerVersions(
      withServerTimes(current.messages, fetched.messages),
      fetched.messages,
    );
    if (fetched.messages.length <= current.messages.length) {
      return {
        ...fetched,
        messages: local,
        queued_messages: fetched.queued_messages ?? [],
      };
    }
    return {
      ...fetched,
      messages: [...local, ...fetched.messages.slice(current.messages.length)],
      queued_messages: fetched.queued_messages ?? [],
    };
  }

  async function _readCachedConversation(id: string): Promise<ConversationDetail | null> {
    if (!window.crypto?.subtle) return null;
    try {
      const storageKey = _getCachedConversationStorageKey(id);
      if (!storageKey) return null;
      const raw = window.localStorage.getItem(storageKey);
      if (!raw) return null;
      const payload = JSON.parse(raw) as EncryptedChatCachePayload;
      if (payload.v !== 1) return null;
      const key = await _getChatCacheCryptoKey();
      if (!key) return null;
      const iv = _base64ToBytes(payload.iv);
      const data = _base64ToBytes(payload.data);
      const decrypted = await window.crypto.subtle.decrypt(
        { name: "AES-GCM", iv: _bytesToArrayBuffer(iv) },
        key,
        _bytesToArrayBuffer(data),
      );
      const parsed = JSON.parse(new TextDecoder().decode(decrypted)) as ConversationDetail;
      return { ...parsed, queued_messages: parsed.queued_messages ?? [] };
    } catch {
      _removeCachedConversation(id);
      return null;
    }
  }

  async function _writeCachedConversation(conversation: ConversationDetail): Promise<void> {
    if (!window.crypto?.subtle) return;
    try {
      const storageKey = _getCachedConversationStorageKey(conversation.id);
      if (!storageKey) return;
      const key = await _getChatCacheCryptoKey();
      if (!key) return;
      const iv = window.crypto.getRandomValues(new Uint8Array(12));
      const plaintext = new TextEncoder().encode(JSON.stringify(conversation));
      const encrypted = await window.crypto.subtle.encrypt(
        { name: "AES-GCM", iv: _bytesToArrayBuffer(iv) },
        key,
        _bytesToArrayBuffer(plaintext),
      );
      const payload: EncryptedChatCachePayload = {
        v: 1,
        iv: _bytesToBase64(iv),
        data: _bytesToBase64(new Uint8Array(encrypted)),
      };
      window.localStorage.setItem(storageKey, JSON.stringify(payload));
    } catch {
      // Cache writes are best-effort; chat still works from the backend.
    }
  }

  async function _getChatCacheCryptoKey(): Promise<CryptoKey | null> {
    if (!window.crypto?.subtle) return null;
    const userId = _getCurrentUserId();
    if (!userId) return null;
    const keyMaterial = await window.crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(`${CHAT_CACHE_CRYPTO_CONTEXT}:${userId}`),
    );
    return window.crypto.subtle.importKey(
      "raw",
      keyMaterial,
      "AES-GCM",
      false,
      ["encrypt", "decrypt"],
    );
  }

  function _removeCachedConversation(id: string): void {
    const storageKey = _getCachedConversationStorageKey(id);
    if (storageKey) {
      window.localStorage.removeItem(storageKey);
    }
  }

  function _clearCachedConversations(): void {
    const userId = _getCurrentUserId();
    const prefix = userId ? `${CHAT_CACHE_KEY_PREFIX}:${userId}:` : `${CHAT_CACHE_KEY_PREFIX}:`;
    const keys = Array.from({ length: window.localStorage.length }, (_, index) =>
      window.localStorage.key(index),
    ).filter((key): key is string => key?.startsWith(prefix) ?? false);
    keys.forEach((key) => window.localStorage.removeItem(key));
  }

  function _getCachedConversationStorageKey(id: string): string | null {
    const userId = _getCurrentUserId();
    return userId ? `${CHAT_CACHE_KEY_PREFIX}:${userId}:${id}` : null;
  }

  function _getCurrentUserId(): string | null {
    return authStore.user?.id ?? null;
  }

  function _getHttpStatus(error: unknown): number | null {
    if (typeof error !== "object" || error === null || !("response" in error)) {
      return null;
    }
    const response = (error as { response?: unknown }).response;
    if (typeof response !== "object" || response === null || !("status" in response)) {
      return null;
    }
    const status = (response as { status?: unknown }).status;
    return typeof status === "number" ? status : null;
  }

  function _bytesToBase64(bytes: Uint8Array): string {
    let binary = "";
    bytes.forEach((byte) => {
      binary += String.fromCharCode(byte);
    });
    return window.btoa(binary);
  }

  function _base64ToBytes(value: string): Uint8Array {
    const binary = window.atob(value);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) {
      bytes[index] = binary.charCodeAt(index);
    }
    return bytes;
  }

  function _bytesToArrayBuffer(bytes: Uint8Array): ArrayBuffer {
    return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) as ArrayBuffer;
  }

  function _refreshConversationTimestamp(id: string): void {
    conversations.value = conversations.value.map((c) =>
      c.id === id ? { ...c, updated_at: new Date().toISOString() } : c,
    );
    if (activeConversation.value?.id === id) {
      activeConversation.value = {
        ...activeConversation.value,
        updated_at: new Date().toISOString(),
      };
      void _writeCachedConversation(activeConversation.value);
    }
  }

  return {
    conversations,
    sortedConversations,
    activeConversation,
    isSidebarOpen,
    isLoadingConversations,
    isLoadingMessages,
    isSendingMessage,
    streamStatesByConv,
    contextUsageByConv,
    getStreamState,
    quickPrompts,
    toggleSidebar,
    openSidebar,
    closeSidebar,
    loadConversations,
    loadConversation,
    refreshConversation,
    createConversation,
    renameConversation,
    togglePin,
    deleteConversation,
    clearConversations,
    sendMessage,
    sendQueuedMessageNow,
    editMessage,
    regenerateReply,
    selectReplyVersion,
    cancelStreaming,
    updateQueuedMessage,
    deleteQueuedMessage,
    markConversationRead,
    loadQuickPrompts,
    saveQuickPrompts,
    loadContextSummary,
  };
});
