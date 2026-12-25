import { inject, type Component, type InjectionKey } from "vue";

import type {
  BrowserVaultEntry,
  BrowserVaultEntryInput,
  CodexDeviceSignInPoll,
  CodexDeviceSignInStart,
  CreateCredentialRequest,
  Credential,
  CredentialListItem,
  CredentialTestRequest,
  CredentialTestResponse,
  LLMModel,
  ModelRouterConfigResponse,
  UpdateCredentialRequest,
} from "@/types/credential";
import type {
  AgentMemoryAiInsertRequest,
  AgentMemoryAiInsertResponse,
  AgentMemoryClearResponse,
  AgentMemoryEdgeDTO,
  AgentMemoryGraphResponse,
  AgentMemoryNodeDTO,
} from "@/types/agentMemory";
import type { HitlFilter, HitlQueue } from "@/types/dashboard";
import type { ClarifyKnowledgeBase } from "@/types/clarify";
import type { HITLDecisionPayload } from "@/types/workflow";
import type { ClarifyDataTables } from "@/composables/clarifyDataTables";
import type { InteractiveVoice } from "@/composables/interactiveVoice";
import type { TextToSpeechPlayer } from "@/composables/textToSpeechPlayer";

/*
 * Ports: what a presentational component needs from the app that hosts it.
 *
 * Heym Work renders some of Heym's components inside its own app, where `@/services/api`, the
 * Pinia stores and the router are Work's or do not exist. Those components never import them.
 * They take data through props and get everything else from a port the host provides: Heym
 * installs its implementations in `main.ts` (`installHeymPorts`), Work installs its own.
 * `presentationalImports.test.ts` lists the components and fails when one imports them again.
 *
 * Each port is the thing the component used to import, so the code below the injection line
 * reads as before.
 */

/** The run a pending review came from. */
export interface HitlRunTarget {
  workflowId: string;
  executionId?: string;
}

/**
 * The HITL carousel's pending reviews: Heym's `hitlApi` calls, and opening the run in the editor.
 * `inbox` narrows to one workflow (and step) when the widget has a filter.
 */
export interface HitlPort {
  /** The reviews of these workflows and steps; of every workflow of the viewer without any. */
  inbox: (sources: readonly HitlFilter[]) => Promise<HitlQueue>;
  inboxDecide: (requestId: string, payload: HITLDecisionPayload) => Promise<unknown>;
  openRun: (target: HitlRunTarget) => void;
}

export const hitlPortKey: InjectionKey<HitlPort> = Symbol("hitlPort");

/**
 * Voice mode's speech out and speech in. Heym provides its composables; a host builds the same
 * pair over its own API with `createTextToSpeechPlayer` and `createInteractiveVoice`.
 */
export interface VoicePort {
  useTextToSpeech: () => TextToSpeechPlayer;
  useInteractiveVoice: (onUtterance: (text: string) => void) => InteractiveVoice;
}

export const voicePortKey: InjectionKey<VoicePort> = Symbol("voicePort");

/**
 * The data tables and vector stores a clarification card can show or create.
 */
export interface ClarifyPort {
  useClarifyDataTables: () => ClarifyDataTables;
  getVectorStore: (id: string) => Promise<ClarifyKnowledgeBase>;
  vectorStoreDialog: Component;
  canCreateVectorStore: () => boolean;
}

export const clarifyPortKey: InjectionKey<ClarifyPort> = Symbol("clarifyPort");

/** The entries in a browser agent's vault, by the id of its credential. */
export interface BrowserVaultPort {
  list: (credentialId: string) => Promise<BrowserVaultEntry[]>;
  create: (credentialId: string, data: BrowserVaultEntryInput) => Promise<BrowserVaultEntry>;
  update: (credentialId: string, entryId: string, data: BrowserVaultEntryInput) => Promise<BrowserVaultEntry>;
  delete: (credentialId: string, entryId: string) => Promise<void>;
  /**
   * Asks before an entry is deleted, in the host's own dialog; without it the browser asks. It takes
   * `open`, `name`, `busy` and `error`, and answers with `confirm` or `cancel`.
   */
  deleteDialog?: Component;
}

/**
 * The credential calls the credential dialog makes: create, edit, test, model lists and OAuth.
 * Heym provides `credentialsApi`. The dialog hands the OAuth methods to its popup unbound, so an
 * implementation must not rely on `this`.
 */
export interface CredentialsPort {
  get: (id: string) => Promise<Credential>;
  create: (data: CreateCredentialRequest) => Promise<Credential>;
  update: (id: string, data: UpdateCredentialRequest) => Promise<Credential>;
  testConnection: (data: CredentialTestRequest) => Promise<CredentialTestResponse>;
  getModels: (id: string) => Promise<LLMModel[]>;
  getModelRouterConfig: (id: string) => Promise<ModelRouterConfigResponse>;
  listLLM: () => Promise<CredentialListItem[]>;
  listDecision: () => Promise<CredentialListItem[]>;
  googleSheetsOAuthAuthorize: (credentialId: string) => Promise<{ auth_url: string }>;
  googleMeetOAuthAuthorize?: (credentialId: string) => Promise<{ auth_url: string }>;
  gmailOAuthAuthorize?: (credentialId: string) => Promise<{ auth_url: string }>;
  outlookOAuthAuthorize?: (credentialId: string) => Promise<{ auth_url: string }>;
  outlookCalendarOAuthAuthorize?: (credentialId: string) => Promise<{ auth_url: string }>;
  googleDriveOAuthAuthorize: (credentialId: string) => Promise<{ auth_url: string }>;
  bigQueryOAuthAuthorize: (credentialId: string) => Promise<{ auth_url: string }>;
  notionOAuthAuthorize: (credentialId: string) => Promise<{ auth_url: string }>;
  linearOAuthAuthorize: (credentialId: string) => Promise<{ auth_url: string }>;
  codexOAuthStart: () => Promise<{ authorize_url: string; state: string }>;
  codexOAuthComplete: (
    state: string,
    redirectUrl: string,
  ) => Promise<{ config: Record<string, unknown>; account_id: string }>;
  codexDeviceStart: () => Promise<CodexDeviceSignInStart>;
  codexDevicePoll: (state: string) => Promise<CodexDeviceSignInPoll>;
  /** Left out where the host has no vault; the dialog then shows none. */
  vault?: BrowserVaultPort;
}

export const credentialsPortKey: InjectionKey<CredentialsPort> = Symbol("credentialsPort");

/** A document a chat attaches by reference, after the host stored it. */
export interface ChatUploadedFile {
  id: string;
  name: string;
  mime: string;
  size: number;
}

/**
 * Where the chat composer puts document attachments (PDF, spreadsheets, DOCX, CSV, JSON) so the
 * chat opens them in the file sandbox instead of pasting them into the message. Heym uploads to
 * Drive. `upload` rejects with an Error whose message can be shown as is.
 */
export interface ChatFilesPort {
  upload: (file: File) => Promise<ChatUploadedFile>;
}

export const chatFilesPortKey: InjectionKey<ChatFilesPort> = Symbol("chatFilesPort");

/** A workflow as the memory dialog's share picker reads it: its agents and their labels. */
export interface AgentMemoryWorkflow {
  nodes: Array<{ id: string; type: string; data?: { label?: unknown } }>;
}

/**
 * The calls the agent memory dialog makes: Heym's `workflowApi` memory calls, the workflow list
 * and one workflow for sharing memory with another agent, and `getErrorDetail` for messages.
 */
export interface AgentMemoryPort {
  workflowApi: {
    getAgentMemoryGraph: (workflowId: string, canvasNodeId: string) => Promise<AgentMemoryGraphResponse>;
    createAgentMemoryNode: (
      workflowId: string,
      canvasNodeId: string,
      body: { entity_name: string; entity_type: string; properties?: Record<string, unknown>; confidence?: number },
    ) => Promise<AgentMemoryNodeDTO>;
    updateAgentMemoryNode: (
      workflowId: string,
      memoryNodeId: string,
      body: { entity_name?: string; entity_type?: string; properties?: Record<string, unknown>; confidence?: number },
    ) => Promise<AgentMemoryNodeDTO>;
    deleteAgentMemoryNode: (workflowId: string, memoryNodeId: string) => Promise<void>;
    createAgentMemoryEdge: (
      workflowId: string,
      canvasNodeId: string,
      body: {
        source_entity_name: string;
        target_entity_name: string;
        relationship_type: string;
        properties?: Record<string, unknown>;
        confidence?: number;
      },
    ) => Promise<AgentMemoryEdgeDTO>;
    deleteAgentMemoryEdge: (workflowId: string, memoryEdgeId: string) => Promise<void>;
    aiInsertAgentMemory: (
      workflowId: string,
      canvasNodeId: string,
      body: AgentMemoryAiInsertRequest,
    ) => Promise<AgentMemoryAiInsertResponse>;
    clearAgentMemoryGraph: (workflowId: string, canvasNodeId: string) => Promise<AgentMemoryClearResponse>;
    list: () => Promise<Array<{ id: string; name: string }>>;
    get: (id: string) => Promise<AgentMemoryWorkflow>;
  };
  getErrorDetail: (error: unknown, fallback: string) => string;
}

export const agentMemoryPortKey: InjectionKey<AgentMemoryPort> = Symbol("agentMemoryPort");

/** Returns the host's implementation of a port; throws when the host did not provide one. */
export function usePort<T>(key: InjectionKey<T>): T {
  const port = inject(key, null);
  if (port === null) {
    throw new Error(
      `${key.description ?? "A port"} is not provided. The host app provides it (Heym: installHeymPorts() in main.ts).`,
    );
  }
  return port;
}
