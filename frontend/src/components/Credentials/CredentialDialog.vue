<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { Eye, EyeOff } from "lucide-vue-next";

import type {
  Credential,
  CredentialConfig,
  CredentialType,
  VectorStoreBackend,
} from "@/types/credential";
import type { CodexSignInResult } from "@/components/Credentials/codexDeviceSignIn";
import type { OAuthPopup } from "@/components/Credentials/useOAuthPopup";

import CodexChatGptSignIn from "@/components/Credentials/CodexChatGptSignIn.vue";
import ModelRouterFields from "@/components/Credentials/modelRouter/ModelRouterFields.vue";
import {
  buildModelRouterConfig,
  emptyModelRouterForm,
  formFromModelRouterConfig,
  validateModelRouterForm,
  type ModelRouterForm,
} from "@/components/Credentials/modelRouter/modelRouterConfig";
import GoogleEndpointFields from "@/components/Credentials/GoogleEndpointFields.vue";
import {
  buildGoogleConfig,
  googleEndpointForm,
  hasGoogleEndpointChange,
  isGoogleEndpointComplete,
} from "@/components/Credentials/googleEndpoint";
import JiraCredentialFields from "@/components/Credentials/jira/JiraCredentialFields.vue";
import {
  buildJiraCredentialConfig,
  isJiraCredentialComplete,
  jiraIncompleteMessage,
  normalizeJiraAuthMode,
  type JiraAuthMode,
  type JiraCredentialForm,
} from "@/components/Credentials/jira/jiraCredentialConfig";
import OAuthAuthorizeLink from "@/components/Credentials/OAuthAuthorizeLink.vue";
import BrowserSessionFields from "@/components/Credentials/BrowserSessionFields.vue";
import BrowserVault from "@/components/Credentials/BrowserVault.vue";
import OutlookExchangeFields from "@/components/Credentials/OutlookExchangeFields.vue";
import SlackBotCredentialFields from "@/components/Credentials/SlackBotCredentialFields.vue";
import { useOAuthPopup } from "@/components/Credentials/useOAuthPopup";
import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import SearchableSelect from "@/components/ui/SearchableSelect.vue";
import Select from "@/components/ui/Select.vue";
import { credentialsPortKey, usePort } from "@/ports";
import { credentialSaveErrorMessage } from "@/components/Credentials/credentialSaveError";
import { AWS_REGION_OPTIONS } from "@/lib/awsRegions";
import { isWebsiteAddress, readCookieExport } from "@/lib/browserCookies";
import {
  CREDENTIAL_TYPE_DESCRIPTIONS,
  CREDENTIAL_TYPE_LABELS,
} from "@/types/credential";

interface Props {
  open: boolean;
  credential?: Credential | null;
  presetType?: CredentialType;
  presetName?: string;
  // The kinds a new credential can be. With one kind there is nothing to choose.
  types?: readonly CredentialType[];
  // Chat: finish as soon as an OAuth connection succeeds instead of waiting for Done.
  completeOnConnect?: boolean;
}

const props = defineProps<Props>();

const emit = defineEmits<{
  close: [];
  saved: [credential: Credential];
}>();

const credentialsApi = usePort(credentialsPortKey);

const isEditing = computed(() => !!props.credential);

const name = ref("");
const type = ref<CredentialType>("openai");
const apiKey = ref("");
const codexAccessToken = ref("");
const codexAuthMode = ref<"chatgpt" | "access_token">("chatgpt");
const codexOAuthConfig = ref<Record<string, unknown> | null>(null);
const codexSignedInAccount = ref("");
const baseUrl = ref("");
const googleForm = ref(googleEndpointForm());
const jiraEmail = ref("");
const jiraDeployment = ref<"cloud" | "data_center">("cloud");
const jiraApiVersion = ref("3");
const jiraTesting = ref(false);
const jiraTestSuccess = ref<boolean | null>(null);
const jiraTestMessage = ref("");
const jiraAuthMode = ref<JiraAuthMode>("basic");
const jiraOriginalAuthMode = ref<JiraAuthMode | undefined>(undefined);
const jiraForm = computed(
  (): JiraCredentialForm => ({
    email: jiraEmail.value,
    secret: apiKey.value,
    baseUrl: baseUrl.value,
    deployment: jiraDeployment.value,
    apiVersion: jiraApiVersion.value,
    authMode: jiraAuthMode.value,
  }),
);
const bearerToken = ref("");
const headerKey = ref("");
const headerValue = ref("");
const telegramBotToken = ref("");
const telegramSecretToken = ref("");
const webhookUrl = ref("");
const signingSecret = ref("");
const slackBotToken = ref("");
const discordPublicKey = ref("");
const imapHost = ref("");
const imapPort = ref("993");
const imapUsername = ref("");
const imapPassword = ref("");
const imapMailbox = ref("INBOX");
const imapUseSsl = ref(true);
const smtpServer = ref("");
const smtpPort = ref("587");
const smtpEmail = ref("");
const smtpFrom = ref("");
const smtpPassword = ref("");
const redisHost = ref("");
const redisPort = ref("6379");
const redisPassword = ref("");
const redisDb = ref("0");
const clickhouseHost = ref("");
const clickhousePort = ref("8443");
const clickhouseUsername = ref("default");
const clickhousePassword = ref("");
const clickhouseDatabase = ref("default");
const clickhouseSecure = ref(true);
const qdrantHost = ref("");
const qdrantPort = ref("6333");
const qdrantApiKey = ref("");
const qdrantOpenaiApiKey = ref("");
const pgvectorOpenaiApiKey = ref("");
const ragEmbeddingBaseUrl = ref("");
const ragEmbeddingApiKey = ref("");
const ragEmbeddingModel = ref("");
const ragEmbeddingDimensions = ref("1536");
const ragRequestDimensions = ref(false);
const modelRouterForm = ref<ModelRouterForm>(emptyModelRouterForm());
const decisionBaseUrl = ref("https://api.typesafe.ai");
const decisionApiKey = ref("");
const decisionTestModel = ref("jev-latest");
const decisionTesting = ref(false);
const decisionTestSuccess = ref<boolean | null>(null);
const decisionTestMessage = ref("");
const ragDbType = ref<VectorStoreBackend>("qdrant");
const ragQdrantHost = ref("");
const ragQdrantPort = ref("6333");
const ragQdrantApiKey = ref("");
const ragTesting = ref(false);
const ragTestSuccess = ref<boolean | null>(null);
const ragTestMessage = ref("");
const gristApiKey = ref("");
const gristServerUrl = ref("");
const rabbitmqHost = ref("");
const rabbitmqPort = ref("5672");
const rabbitmqUsername = ref("");
const rabbitmqPassword = ref("");
const rabbitmqVhost = ref("/");
const cohereApiKey = ref("");
const cohereBaseUrl = ref("");
const cohereModel = ref("");
// Loaded values, so an edit that only changes the URL or model still counts as a change.
const cohereStoredBaseUrl = ref("");
const cohereStoredModel = ref("");
const flaresolverrUrl = ref("");
const browserSession = ref({ address: "", cookies: "" });
const browserVault = ref<{ savePending: () => Promise<boolean> } | null>(null);
const appOrigin = window.location.origin;
const gsClientId = ref("");
const gsClientSecret = ref("");
const gsOAuthConnected = ref(false);
const gsOAuthConnecting = ref(false);
// Holds the credential fetched after a successful OAuth flow in this session
const gsConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
const gdClientId = ref("");
const gdClientSecret = ref("");
const gdOAuthConnected = ref(false);
const gdOAuthConnecting = ref(false);
const gdConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
const gmClientId = ref("");
const gmClientSecret = ref("");
const gmOAuthConnected = ref(false);
const gmOAuthConnecting = ref(false);
const gmConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
const gmailClientId = ref("");
const gmailClientSecret = ref("");
const gmailOAuthConnected = ref(false);
const gmailOAuthConnecting = ref(false);
const gmailConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
const outlookClientId = ref("");
const outlookClientSecret = ref("");
const outlookTenant = ref("common");
const outlookOAuthConnected = ref(false);
const outlookOAuthConnecting = ref(false);
const outlookConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
/** Outlook Mail and Outlook Calendar share one Entra app form; only the permission differs. */
const isOutlookType = (value: string | undefined): boolean => value === "outlook" || value === "outlook_calendar";
/** Microsoft account (OAuth, default) or an on-premises Exchange Server (EWS). */
const outlookAuthMode = ref<"oauth" | "ews">("oauth");
const outlookEwsEmail = ref("");
const outlookEwsUsername = ref("");
const outlookEwsPassword = ref("");
const outlookEwsServer = ref("");
const OUTLOOK_AUTH_MODE_OPTIONS = [
  { value: "oauth", label: "Microsoft account (Outlook.com, Hotmail, Microsoft 365)" },
  { value: "ews", label: "Exchange Server (on-premises)" },
];
const bqClientId = ref("");
const bqClientSecret = ref("");
const bqOAuthConnected = ref(false);
const bqOAuthConnecting = ref(false);
const bqConnectedCredential = ref<import("@/types/credential").Credential | null>(null);
const supabaseUrl = ref("");
const supabaseKey = ref("");
const supabaseSchema = ref("public");
const supabaseTesting = ref(false);
const supabaseTestSuccess = ref<boolean | null>(null);
const supabaseTestMessage = ref("");
const linearTesting = ref(false);
const linearTestSuccess = ref<boolean | null>(null);
const linearTestMessage = ref("");
const linearAuthMode = ref<"api_key" | "oauth">("api_key");
const linearClientId = ref("");
const linearClientSecret = ref("");
const linearOAuthConnected = ref(false);
const linearOAuthConnecting = ref(false);
const linearConnectedCredential = ref<Credential | null>(null);
const notionToken = ref("");
const notionAuthMode = ref<"token" | "oauth">("token");
const notionClientId = ref("");
const notionClientSecret = ref("");
const notionOAuthConnected = ref(false);
const notionOAuthConnecting = ref(false);
const notionConnectedCredential = ref<Credential | null>(null);
const notionTesting = ref(false);
const notionTestSuccess = ref<boolean | null>(null);
const notionTestMessage = ref("");
const sentryTesting = ref(false);
const sentryTestSuccess = ref<boolean | null>(null);
const sentryTestMessage = ref("");
const s3AccessKeyId = ref("");
const s3SecretAccessKey = ref("");
const s3Region = ref("us-east-1");
const s3SessionToken = ref("");
const showApiKey = ref(false);
const saving = ref(false);
const error = ref("");

function completeOAuthConnection(credential: Credential): void {
  if (!props.completeOnConnect) return;
  emit("saved", credential);
  emit("close");
}

const googleFlowConfig = {
  features: "width=520,height=620",
  successType: "google-oauth-success",
  errorType: "google-oauth-error",
  failureMessage: "OAuth authorization failed",
  onConnected: completeOAuthConnection,
};

const gsOAuth = useOAuthPopup(
  {
    connecting: gsOAuthConnecting,
    connected: gsOAuthConnected,
    connectedCredential: gsConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "google-oauth" },
);
const gdOAuth = useOAuthPopup(
  {
    connecting: gdOAuthConnecting,
    connected: gdOAuthConnected,
    connectedCredential: gdConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "google-oauth" },
);
const gmOAuth = useOAuthPopup(
  {
    connecting: gmOAuthConnecting,
    connected: gmOAuthConnected,
    connectedCredential: gmConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "google-oauth" },
);
const gmailOAuth = useOAuthPopup(
  {
    connecting: gmailOAuthConnecting,
    connected: gmailOAuthConnected,
    connectedCredential: gmailConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "google-oauth" },
);
const outlookOAuth = useOAuthPopup(
  {
    connecting: outlookOAuthConnecting,
    connected: outlookOAuthConnected,
    connectedCredential: outlookConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "microsoft-oauth" },
);
const bqOAuth = useOAuthPopup(
  {
    connecting: bqOAuthConnecting,
    connected: bqOAuthConnected,
    connectedCredential: bqConnectedCredential,
    error,
  },
  { ...googleFlowConfig, windowName: "bq-oauth" },
);
const linearOAuth = useOAuthPopup(
  {
    connecting: linearOAuthConnecting,
    connected: linearOAuthConnected,
    connectedCredential: linearConnectedCredential,
    error,
  },
  {
    windowName: "linear-oauth",
    features: "width=520,height=680",
    successType: "linear-oauth-success",
    errorType: "linear-oauth-error",
    failureMessage: "Linear OAuth authorization failed",
    onConnected: completeOAuthConnection,
  },
);
const notionOAuth = useOAuthPopup(
  {
    connecting: notionOAuthConnecting,
    connected: notionOAuthConnected,
    connectedCredential: notionConnectedCredential,
    error,
  },
  {
    windowName: "notion-oauth",
    features: "width=520,height=680",
    successType: "notion-oauth-success",
    errorType: "notion-oauth-error",
    failureMessage: "Notion OAuth authorization failed",
    onConnected: completeOAuthConnection,
  },
);

function resetOAuthFlows(): void {
  for (const flow of [gsOAuth, gdOAuth, gmOAuth, gmailOAuth, outlookOAuth, bqOAuth, linearOAuth, notionOAuth]) {
    flow.reset();
  }
}

// Reuse the credential an earlier attempt in this dialog created: a second create fails
// on the unique name.
async function saveOAuthCredential(
  credentialType: CredentialType,
  flow: OAuthPopup,
): Promise<string> {
  const credentialId = props.credential?.id ?? flow.sessionCredentialId.value;
  if (credentialId) {
    await credentialsApi.update(credentialId, { name: name.value, config: buildConfig() });
    return credentialId;
  }
  const saved = await credentialsApi.create({
    name: name.value,
    type: credentialType,
    config: buildConfig(),
  });
  flow.sessionCredentialId.value = saved.id;
  return saved.id;
}

function parseS3RegionFromMaskedValue(maskedValue: string | null): string {
  if (!maskedValue) {
    return "";
  }
  const match = maskedValue.match(/\(([^)]+)\)$/);
  return match?.[1]?.trim() ?? "";
}

const storedS3Region = computed((): string => {
  if (!props.credential || props.credential.type !== "s3") {
    return "";
  }
  return props.credential.public_fields?.aws_region || parseS3RegionFromMaskedValue(props.credential.masked_value);
});

const hasS3CredentialConfigChange = computed((): boolean => {
  return (
    !!s3AccessKeyId.value.trim() ||
    !!s3SecretAccessKey.value.trim() ||
    !!s3SessionToken.value.trim() ||
    (!!s3Region.value.trim() && s3Region.value.trim() !== storedS3Region.value)
  );
});

const storedSupabaseUrl = computed((): string => {
  if (!props.credential || props.credential.type !== "supabase") {
    return "";
  }
  return props.credential.public_fields?.supabase_url ?? "";
});

const storedSupabaseSchema = computed((): string => {
  if (!props.credential || props.credential.type !== "supabase") {
    return "public";
  }
  return props.credential.public_fields?.supabase_schema ?? "public";
});

const hasSupabaseCredentialConfigChange = computed((): boolean => {
  return (
    supabaseUrl.value.trim() !== storedSupabaseUrl.value ||
    !!supabaseKey.value.trim() ||
    (supabaseSchema.value.trim() || "public") !== storedSupabaseSchema.value
  );
});

const ALL_TYPES: readonly { value: CredentialType; label: string }[] = [
  { value: "openai", label: CREDENTIAL_TYPE_LABELS.openai },
  { value: "codex", label: CREDENTIAL_TYPE_LABELS.codex },
  { value: "opencode", label: CREDENTIAL_TYPE_LABELS.opencode },
  { value: "google", label: CREDENTIAL_TYPE_LABELS.google },
  { value: "github", label: CREDENTIAL_TYPE_LABELS.github },
  { value: "jira", label: CREDENTIAL_TYPE_LABELS.jira },
  { value: "linear", label: CREDENTIAL_TYPE_LABELS.linear },
  { value: "elevenlabs", label: CREDENTIAL_TYPE_LABELS.elevenlabs },
  { value: "custom", label: CREDENTIAL_TYPE_LABELS.custom },
  { value: "bearer", label: CREDENTIAL_TYPE_LABELS.bearer },
  { value: "header", label: CREDENTIAL_TYPE_LABELS.header },
  { value: "telegram", label: CREDENTIAL_TYPE_LABELS.telegram },
  { value: "discord", label: CREDENTIAL_TYPE_LABELS.discord },
  { value: "discord_trigger", label: CREDENTIAL_TYPE_LABELS.discord_trigger },
  { value: "slack", label: CREDENTIAL_TYPE_LABELS.slack },
  { value: "slack_trigger", label: CREDENTIAL_TYPE_LABELS.slack_trigger },
  { value: "slack_bot", label: CREDENTIAL_TYPE_LABELS.slack_bot },
  { value: "imap", label: CREDENTIAL_TYPE_LABELS.imap },
  { value: "smtp", label: CREDENTIAL_TYPE_LABELS.smtp },
  { value: "redis", label: CREDENTIAL_TYPE_LABELS.redis },
  { value: "qdrant", label: CREDENTIAL_TYPE_LABELS.qdrant },
  { value: "pgvector", label: CREDENTIAL_TYPE_LABELS.pgvector },
  { value: "rag", label: CREDENTIAL_TYPE_LABELS.rag },
  { value: "decision", label: CREDENTIAL_TYPE_LABELS.decision },
  { value: "model_router", label: CREDENTIAL_TYPE_LABELS.model_router },
  { value: "grist", label: CREDENTIAL_TYPE_LABELS.grist },
  { value: "rabbitmq", label: CREDENTIAL_TYPE_LABELS.rabbitmq },
  { value: "cohere", label: CREDENTIAL_TYPE_LABELS.cohere },
  { value: "flaresolverr", label: CREDENTIAL_TYPE_LABELS.flaresolverr },
  { value: "google_sheets", label: CREDENTIAL_TYPE_LABELS.google_sheets },
  { value: "google_drive", label: CREDENTIAL_TYPE_LABELS.google_drive },
  { value: "google_meet", label: CREDENTIAL_TYPE_LABELS.google_meet },
  { value: "gmail", label: CREDENTIAL_TYPE_LABELS.gmail },
  { value: "outlook", label: CREDENTIAL_TYPE_LABELS.outlook },
  { value: "outlook_calendar", label: CREDENTIAL_TYPE_LABELS.outlook_calendar },
  { value: "bigquery", label: CREDENTIAL_TYPE_LABELS.bigquery },
  { value: "supabase", label: CREDENTIAL_TYPE_LABELS.supabase },
  { value: "clickhouse", label: CREDENTIAL_TYPE_LABELS.clickhouse },
  { value: "notion", label: CREDENTIAL_TYPE_LABELS.notion },
  { value: "sentry", label: CREDENTIAL_TYPE_LABELS.sentry },
  { value: "s3", label: CREDENTIAL_TYPE_LABELS.s3 },
  { value: "browser_session", label: CREDENTIAL_TYPE_LABELS.browser_session },
];
const typeOptions = computed(() =>
  props.types ? ALL_TYPES.filter((option) => props.types?.includes(option.value)) : [...ALL_TYPES],
);

function applyDecisionPublicFields(credential: Credential | null | undefined): void {
  const fields = credential?.type === "decision" ? credential.public_fields : undefined;
  decisionBaseUrl.value = fields?.base_url ?? "https://api.typesafe.ai";
  // Never prefilled: the key is write-only, and blank means "keep the stored one".
  decisionApiKey.value = "";
}

function applyCoherePublicFields(credential: Credential | null | undefined): void {
  const fields = credential?.type === "cohere" ? credential.public_fields : undefined;
  cohereBaseUrl.value = fields?.base_url ?? "";
  cohereModel.value = fields?.model ?? "";
  cohereStoredBaseUrl.value = cohereBaseUrl.value;
  cohereStoredModel.value = cohereModel.value;
  cohereApiKey.value = "";
}

async function applyModelRouterCredential(
  credential: Credential | null | undefined,
): Promise<void> {
  // The config is not in `public_fields` and not in the credential detail response, so
  // it comes from the dedicated read endpoint.
  modelRouterForm.value = emptyModelRouterForm();
  if (credential?.type !== "model_router") return;
  try {
    modelRouterForm.value = formFromModelRouterConfig(
      await credentialsApi.getModelRouterConfig(credential.id),
    );
  } catch {
    // Leave the blank form up rather than a half-filled one the user might save over.
    modelRouterForm.value = emptyModelRouterForm();
  }
}

function applyRagPublicFields(credential: Credential | null | undefined): void {
  const fields = credential?.type === "rag" ? credential.public_fields : undefined;
  ragEmbeddingBaseUrl.value = fields?.embedding_base_url ?? "";
  ragEmbeddingApiKey.value = "";
  ragEmbeddingModel.value = fields?.embedding_model ?? "";
  ragEmbeddingDimensions.value = fields?.embedding_dimensions ?? "1536";
  ragDbType.value = fields?.db_type === "pgvector" ? "pgvector" : "qdrant";
  ragRequestDimensions.value =
    ragDbType.value === "pgvector" && fields?.embedding_request_dimensions === "true";
  ragQdrantHost.value = fields?.qdrant_host ?? "";
  ragQdrantPort.value = fields?.qdrant_port ?? "6333";
  ragQdrantApiKey.value = "";
  ragTesting.value = false;
  ragTestSuccess.value = null;
  ragTestMessage.value = "";
}

const ragDbTypeOptions: { value: VectorStoreBackend; label: string }[] = [
  { value: "qdrant", label: "Qdrant" },
  { value: "pgvector", label: "Postgres (pgvector)" },
];

const PGVECTOR_FIXED_DIMENSIONS = "1536";

// pgvector's column is a fixed vector(1536), so the field is pinned rather than
// left editable with an error the user can only resolve one way. The shorten option
// is meaningless for Qdrant, which sizes each collection freely — this watcher is the
// single place that clears it, so what the checkbox shows is always what gets saved.
watch(ragDbType, (dbType) => {
  if (dbType === "pgvector") {
    ragEmbeddingDimensions.value = PGVECTOR_FIXED_DIMENSIONS;
  } else {
    ragRequestDimensions.value = false;
  }
});

watch(
  () => props.open,
  (open) => {
    resetOAuthFlows();
    if (open) {
      if (props.credential) {
        name.value = props.credential.name;
        type.value = props.credential.type;
        apiKey.value = "";
        googleForm.value = googleEndpointForm(
          props.credential.type === "google" ? props.credential.public_fields : null,
        );
        codexAccessToken.value = "";
        resetCodexOAuthState();
        codexAuthMode.value =
          props.credential.public_fields?.auth_mode === "access_token"
            ? "access_token"
            : "chatgpt";
        codexSignedInAccount.value =
          props.credential.public_fields?.account_id || "";
        baseUrl.value =
          props.credential.type === "jira" ||
          props.credential.type === "opencode" ||
          props.credential.type === "github" ||
          props.credential.type === "sentry" ||
          props.credential.type === "custom"
            ? props.credential.public_fields?.base_url ?? ""
            : "";
        jiraEmail.value =
          props.credential.type === "jira"
            ? props.credential.public_fields?.email ?? ""
            : "";
        jiraDeployment.value =
          props.credential.type === "jira" &&
          props.credential.public_fields?.deployment === "data_center"
            ? "data_center"
            : "cloud";
        jiraApiVersion.value =
          props.credential.type === "jira"
            ? props.credential.public_fields?.api_version ?? "3"
            : "3";
        jiraAuthMode.value =
          props.credential.type === "jira"
            ? normalizeJiraAuthMode(props.credential.public_fields?.auth_mode)
            : "basic";
        jiraOriginalAuthMode.value =
          props.credential.type === "jira" ? jiraAuthMode.value : undefined;
        bearerToken.value = "";
        headerKey.value =
          props.credential.public_fields?.header_key ?? props.credential.header_key ?? "";
        headerValue.value = "";
        telegramBotToken.value = "";
        telegramSecretToken.value = "";
        webhookUrl.value = "";
        signingSecret.value = "";
        slackBotToken.value = "";
        discordPublicKey.value = "";
        imapHost.value =
          props.credential.type === "imap"
            ? props.credential.public_fields?.imap_host ?? ""
            : "";
        imapPort.value =
          props.credential.type === "imap"
            ? props.credential.public_fields?.imap_port ?? "993"
            : "993";
        imapUsername.value =
          props.credential.type === "imap"
            ? props.credential.public_fields?.imap_username ?? ""
            : "";
        imapPassword.value = ""; // secret, never pre-filled, same as every other type
        imapMailbox.value =
          props.credential.type === "imap"
            ? props.credential.public_fields?.imap_mailbox ?? "INBOX"
            : "INBOX";
        imapUseSsl.value =
          props.credential.type === "imap"
            ? (props.credential.public_fields?.imap_use_ssl ?? "true") === "true"
            : true;
        smtpServer.value =
          props.credential.type === "smtp"
            ? props.credential.public_fields?.smtp_server ?? ""
            : "";
        smtpPort.value =
          props.credential.type === "smtp"
            ? props.credential.public_fields?.smtp_port ?? "587"
            : "587";
        smtpEmail.value =
          props.credential.type === "smtp"
            ? props.credential.public_fields?.smtp_email ?? ""
            : "";
        smtpFrom.value =
          props.credential.type === "smtp"
            ? props.credential.public_fields?.smtp_from ?? ""
            : "";
        smtpPassword.value = ""; // secret, never pre-filled, same as every other type
        redisHost.value =
          props.credential.type === "redis"
            ? props.credential.public_fields?.redis_host ?? ""
            : "";
        redisPort.value =
          props.credential.type === "redis"
            ? props.credential.public_fields?.redis_port ?? "6379"
            : "6379";
        redisPassword.value = ""; // secret, never pre-filled, same as every other type
        redisDb.value =
          props.credential.type === "redis"
            ? props.credential.public_fields?.redis_db ?? "0"
            : "0";
        clickhouseHost.value =
          props.credential.type === "clickhouse"
            ? props.credential.public_fields?.host ?? ""
            : "";
        clickhousePort.value =
          props.credential.type === "clickhouse"
            ? props.credential.public_fields?.port ?? "8443"
            : "8443";
        clickhouseUsername.value =
          props.credential.type === "clickhouse"
            ? props.credential.public_fields?.username ?? "default"
            : "default";
        clickhousePassword.value = "";   // secret, never pre-filled, same as every other type
        clickhouseDatabase.value =
          props.credential.type === "clickhouse"
            ? props.credential.public_fields?.database ?? "default"
            : "default";
        clickhouseSecure.value =
          props.credential.type === "clickhouse"
            ? (props.credential.public_fields?.secure ?? "true") === "true"
            : true;
        qdrantHost.value =
          props.credential.type === "qdrant"
            ? props.credential.public_fields?.qdrant_host ?? ""
            : "";
        qdrantPort.value =
          props.credential.type === "qdrant"
            ? props.credential.public_fields?.qdrant_port ?? "6333"
            : "6333";
        qdrantApiKey.value = "";
        qdrantOpenaiApiKey.value = "";
        pgvectorOpenaiApiKey.value = "";
        applyRagPublicFields(props.credential);
        applyDecisionPublicFields(props.credential);
        applyCoherePublicFields(props.credential);
        void applyModelRouterCredential(props.credential);
        gristApiKey.value = "";
        gristServerUrl.value = "";
        rabbitmqHost.value =
          props.credential.type === "rabbitmq"
            ? props.credential.public_fields?.rabbitmq_host ?? ""
            : "";
        rabbitmqPort.value =
          props.credential.type === "rabbitmq"
            ? props.credential.public_fields?.rabbitmq_port ?? "5672"
            : "5672";
        rabbitmqUsername.value =
          props.credential.type === "rabbitmq"
            ? props.credential.public_fields?.rabbitmq_username ?? ""
            : "";
        rabbitmqPassword.value = "";
        rabbitmqVhost.value =
          props.credential.type === "rabbitmq"
            ? props.credential.public_fields?.rabbitmq_vhost ?? "/"
            : "/";
        cohereApiKey.value = "";
        flaresolverrUrl.value = "";
        browserSession.value = {
          address: props.credential.type === "browser_session" ? props.credential.public_fields?.base_url ?? "" : "",
          cookies: "",
        };
        gsClientId.value = "";
        gsClientSecret.value = "";
        // Detect connected state from masked_value set by the backend
        gsOAuthConnected.value = props.credential.masked_value === "connected";
        gsConnectedCredential.value = null;
        gdClientId.value = "";
        gdClientSecret.value = "";
        gdOAuthConnected.value = props.credential.masked_value === "connected" && props.credential.type === "google_drive";
        gdConnectedCredential.value = null;
        gmClientId.value = "";
        gmClientSecret.value = "";
        gmOAuthConnected.value = props.credential.masked_value === "connected" && props.credential.type === "google_meet";
        gmConnectedCredential.value = null;
        gmailClientId.value = "";
        gmailClientSecret.value = "";
        gmailOAuthConnected.value =
          props.credential.type === "gmail" && !!props.credential.masked_value?.startsWith("connected");
        gmailConnectedCredential.value = null;
        outlookClientId.value = "";
        outlookClientSecret.value = "";
        outlookTenant.value =
          (isOutlookType(props.credential.type) && props.credential.public_fields?.tenant) || "common";
        outlookOAuthConnected.value =
          isOutlookType(props.credential.type) && !!props.credential.masked_value?.startsWith("connected");
        outlookConnectedCredential.value = null;
        const outlookFields = isOutlookType(props.credential.type) ? props.credential.public_fields : undefined;
        outlookAuthMode.value = outlookFields?.auth_mode === "ews" ? "ews" : "oauth";
        outlookEwsEmail.value = outlookFields?.ews_email ?? "";
        outlookEwsUsername.value = outlookFields?.ews_username ?? "";
        outlookEwsPassword.value = "";
        outlookEwsServer.value = outlookFields?.ews_server ?? "";
        bqClientId.value = "";
        bqClientSecret.value = "";
        bqOAuthConnected.value = props.credential.masked_value === "connected" && props.credential.type === "bigquery";
        bqConnectedCredential.value = null;
        supabaseUrl.value =
          props.credential.type === "supabase"
            ? props.credential.public_fields?.supabase_url ?? ""
            : "";
        supabaseKey.value = "";
        supabaseSchema.value =
          props.credential.type === "supabase"
            ? props.credential.public_fields?.supabase_schema ?? "public"
            : "public";
        linearAuthMode.value =
          props.credential.type === "linear" &&
          (props.credential.masked_value === "connected" ||
            props.credential.public_fields?.auth_mode === "oauth")
            ? "oauth"
            : "api_key";
        linearClientId.value = "";
        linearClientSecret.value = "";
        linearOAuthConnected.value =
          props.credential.type === "linear" && props.credential.masked_value === "connected";
        linearOAuthConnecting.value = false;
        linearConnectedCredential.value = null;
        notionToken.value = "";
        notionAuthMode.value =
          props.credential.type === "notion" &&
          (props.credential.masked_value === "connected" ||
            props.credential.masked_value?.startsWith("connected (") ||
            props.credential.public_fields?.auth_mode === "oauth")
            ? "oauth"
            : "token";
        notionClientId.value = "";
        notionClientSecret.value = "";
        notionOAuthConnected.value =
          props.credential.type === "notion" &&
          (props.credential.masked_value === "connected" ||
            props.credential.masked_value?.startsWith("connected (") ||
            false);
        notionOAuthConnecting.value = false;
        notionConnectedCredential.value = null;
        sentryTestSuccess.value = null;
        sentryTestMessage.value = "";
        s3AccessKeyId.value = "";
        s3SecretAccessKey.value = "";
        s3Region.value =
          props.credential.type === "s3"
            ? props.credential.public_fields?.aws_region ||
              parseS3RegionFromMaskedValue(props.credential.masked_value)
            : "";
        s3SessionToken.value = "";
      } else {
        name.value = props.presetName ?? "";
        type.value = props.presetType ?? typeOptions.value[0].value;
        apiKey.value = "";
        codexAccessToken.value = "";
        codexAuthMode.value = "chatgpt";
        resetCodexOAuthState();
        codexSignedInAccount.value = "";
        baseUrl.value = "";
        googleForm.value = googleEndpointForm();
        jiraEmail.value = "";
        jiraDeployment.value = "cloud";
        jiraApiVersion.value = "3";
        jiraAuthMode.value = "basic";
        jiraOriginalAuthMode.value = undefined;
        bearerToken.value = "";
        headerKey.value = "";
        headerValue.value = "";
        telegramBotToken.value = "";
        telegramSecretToken.value = "";
        webhookUrl.value = "";
        signingSecret.value = "";
        slackBotToken.value = "";
        discordPublicKey.value = "";
        imapHost.value = "";
        imapPort.value = "993";
        imapUsername.value = "";
        imapPassword.value = "";
        imapMailbox.value = "INBOX";
        imapUseSsl.value = true;
        smtpServer.value = "";
        smtpPort.value = "587";
        smtpEmail.value = "";
        smtpFrom.value = "";
        smtpPassword.value = "";
        redisHost.value = "";
        redisPort.value = "6379";
        redisPassword.value = "";
        redisDb.value = "0";
        clickhouseHost.value = "";
        clickhousePort.value = "8443";
        clickhouseUsername.value = "default";
        clickhousePassword.value = "";
        clickhouseDatabase.value = "default";
        clickhouseSecure.value = true;
        qdrantHost.value = "";
        qdrantPort.value = "6333";
        qdrantApiKey.value = "";
        qdrantOpenaiApiKey.value = "";
        pgvectorOpenaiApiKey.value = "";
        applyRagPublicFields(null);
        applyDecisionPublicFields(null);
        applyCoherePublicFields(null);
        void applyModelRouterCredential(null);
        gristApiKey.value = "";
        gristServerUrl.value = "";
        rabbitmqHost.value = "";
        rabbitmqPort.value = "5672";
        rabbitmqUsername.value = "";
        rabbitmqPassword.value = "";
        rabbitmqVhost.value = "/";
        cohereApiKey.value = "";
        flaresolverrUrl.value = "";
        browserSession.value = { address: "", cookies: "" };
        gsClientId.value = "";
        gsClientSecret.value = "";
        gsOAuthConnected.value = false;
        gsConnectedCredential.value = null;
        gdClientId.value = "";
        gdClientSecret.value = "";
        gdOAuthConnected.value = false;
        gdConnectedCredential.value = null;
        gmClientId.value = "";
        gmClientSecret.value = "";
        gmOAuthConnected.value = false;
        gmConnectedCredential.value = null;
        gmailClientId.value = "";
        gmailClientSecret.value = "";
        gmailOAuthConnected.value = false;
        gmailConnectedCredential.value = null;
        outlookClientId.value = "";
        outlookClientSecret.value = "";
        outlookTenant.value = "common";
        outlookAuthMode.value = "oauth";
        outlookEwsEmail.value = "";
        outlookEwsUsername.value = "";
        outlookEwsPassword.value = "";
        outlookEwsServer.value = "";
        outlookOAuthConnected.value = false;
        outlookConnectedCredential.value = null;
        bqClientId.value = "";
        bqClientSecret.value = "";
        bqOAuthConnected.value = false;
        bqConnectedCredential.value = null;
        supabaseUrl.value = "";
        supabaseKey.value = "";
        supabaseSchema.value = "public";
        linearAuthMode.value = "api_key";
        linearClientId.value = "";
        linearClientSecret.value = "";
        linearOAuthConnected.value = false;
        linearOAuthConnecting.value = false;
        linearConnectedCredential.value = null;
        notionToken.value = "";
        notionAuthMode.value = "token";
        notionClientId.value = "";
        notionClientSecret.value = "";
        notionOAuthConnected.value = false;
        notionOAuthConnecting.value = false;
        notionConnectedCredential.value = null;
        sentryTestSuccess.value = null;
        sentryTestMessage.value = "";
        s3AccessKeyId.value = "";
        s3SecretAccessKey.value = "";
        s3Region.value = "us-east-1";
        s3SessionToken.value = "";
      }
      showApiKey.value = false;
      error.value = "";
      supabaseTesting.value = false;
      supabaseTestSuccess.value = null;
      supabaseTestMessage.value = "";
      linearTesting.value = false;
      linearTestSuccess.value = null;
      linearTestMessage.value = "";
      jiraTesting.value = false;
      jiraTestSuccess.value = null;
      jiraTestMessage.value = "";
      notionTesting.value = false;
      notionTestSuccess.value = null;
      notionTestMessage.value = "";
      sentryTesting.value = false;
      sentryTestSuccess.value = null;
      sentryTestMessage.value = "";
    }
  }
);

const outlookHasStoredPassword = computed(
  (): boolean =>
    isEditing.value &&
    isOutlookType(props.credential?.type) &&
    props.credential?.public_fields?.auth_mode === "ews",
);
const outlookEwsMode = computed((): boolean => isOutlookType(type.value) && outlookAuthMode.value === "ews");

const isValid = computed(() => {
  if (!name.value.trim()) return false;

  if (type.value === "linear") {
    if (linearAuthMode.value === "oauth") {
      if (!isEditing.value) {
        return linearOAuthConnected.value;
      }
      return (
        linearOAuthConnected.value ||
        props.credential?.masked_value === "connected" ||
        props.credential?.masked_value === "Not connected"
      );
    }
    return !!apiKey.value.trim() || isEditing.value;
  }

  if (type.value === "google") {
    return isGoogleEndpointComplete(googleForm.value) && (!!apiKey.value.trim() || isEditing.value);
  }

  if (
    type.value === "openai" ||
    type.value === "github" ||
    type.value === "sentry" ||
    type.value === "elevenlabs" ||
    type.value === "opencode"
  ) {
    return !!apiKey.value.trim() || isEditing.value;
  } else if (type.value === "jira") {
    return isJiraCredentialComplete({
      ...jiraForm.value,
      isEditing: isEditing.value,
      originalAuthMode: jiraOriginalAuthMode.value,
    });
  } else if (type.value === "codex") {
    if (codexAuthMode.value === "chatgpt") {
      return !!codexOAuthConfig.value || isEditing.value;
    }
    return !!codexAccessToken.value.trim() || isEditing.value;
  } else if (type.value === "custom") {
    return (!!apiKey.value.trim() && !!baseUrl.value.trim()) || isEditing.value;
  } else if (type.value === "bearer") {
    return !!bearerToken.value.trim() || isEditing.value;
  } else if (type.value === "header") {
    return (!!headerKey.value.trim() && !!headerValue.value.trim()) || isEditing.value;
  } else if (type.value === "telegram") {
    return !!telegramBotToken.value.trim() || isEditing.value;
  } else if (type.value === "slack") {
    return !!webhookUrl.value.trim() || isEditing.value;
  } else if (type.value === "discord") {
    return !!webhookUrl.value.trim() || isEditing.value;
  } else if (type.value === "slack_trigger") {
    return !!signingSecret.value.trim() || isEditing.value;
  } else if (type.value === "slack_bot") {
    return !!slackBotToken.value.trim() || isEditing.value;
  } else if (type.value === "discord_trigger") {
    return !!discordPublicKey.value.trim() || isEditing.value;
  } else if (type.value === "imap") {
    return (
      !!imapHost.value.trim() &&
      !!imapPort.value.trim() &&
      !!imapUsername.value.trim() &&
      !!imapPassword.value.trim()
    ) || isEditing.value;
  } else if (type.value === "smtp") {
    return (
      !!smtpServer.value.trim() &&
      !!smtpPort.value.trim() &&
      !!smtpEmail.value.trim() &&
      !!smtpPassword.value.trim()
    ) || isEditing.value;
  } else if (type.value === "redis") {
    return (
      !!redisHost.value.trim() &&
      !!redisPort.value.trim()
    ) || isEditing.value;
  } else if (type.value === "clickhouse") {
    return !!clickhouseHost.value.trim() || isEditing.value;
  } else if (type.value === "qdrant") {
    return (
      !!qdrantHost.value.trim() &&
      !!qdrantPort.value.trim() &&
      !!qdrantOpenaiApiKey.value.trim()
    ) || isEditing.value;
  } else if (type.value === "pgvector") {
    return !!pgvectorOpenaiApiKey.value.trim() || isEditing.value;
  } else if (type.value === "decision") {
    return !!decisionBaseUrl.value.trim();
  } else if (type.value === "model_router") {
    return validateModelRouterForm(modelRouterForm.value) === null;
  } else if (type.value === "rag") {
    return (
      !!ragEmbeddingBaseUrl.value.trim() &&
      !!ragEmbeddingModel.value.trim() &&
      Number(ragEmbeddingDimensions.value) > 0 &&
      (ragDbType.value !== "qdrant" || !!ragQdrantHost.value.trim())
    );
  } else if (type.value === "grist") {
    return (
      !!gristApiKey.value.trim() &&
      !!gristServerUrl.value.trim()
    ) || isEditing.value;
  } else if (type.value === "rabbitmq") {
    return (
      !!rabbitmqHost.value.trim() &&
      !!rabbitmqUsername.value.trim() &&
      !!rabbitmqPassword.value.trim()
    ) || isEditing.value;
  } else if (type.value === "cohere") {
    return !!cohereApiKey.value.trim() || isEditing.value;
  } else if (type.value === "flaresolverr") {
    return !!flaresolverrUrl.value.trim() || isEditing.value;
  } else if (type.value === "browser_session") {
    const { address, cookies } = browserSession.value;
    const pasted = readCookieExport(cookies, address);
    return isWebsiteAddress(address) && !pasted.error && (pasted.usable > 0 || isEditing.value);
  } else if (type.value === "google_sheets") {
    // Valid only when OAuth was completed (new) or when editing an existing credential
    return gsOAuthConnected.value || isEditing.value;
  } else if (type.value === "google_meet") {
    return gmOAuthConnected.value || isEditing.value;
  } else if (type.value === "gmail") {
    return gmailOAuthConnected.value || isEditing.value;
  } else if (isOutlookType(type.value)) {
    if (outlookAuthMode.value === "ews") {
      return !!outlookEwsEmail.value.trim() && (!!outlookEwsPassword.value || outlookHasStoredPassword.value);
    }
    return outlookOAuthConnected.value || isEditing.value;
  } else if (type.value === "google_drive") {
    return gdOAuthConnected.value || isEditing.value;
  } else if (type.value === "bigquery") {
    return bqOAuthConnected.value || isEditing.value;
  } else if (type.value === "supabase") {
    if (isEditing.value) {
      return !!supabaseUrl.value.trim();
    }
    return !!supabaseUrl.value.trim() && !!supabaseKey.value.trim();
  } else if (type.value === "notion") {
    if (notionAuthMode.value === "oauth") {
      if (!isEditing.value) {
        return notionOAuthConnected.value;
      }
      return (
        notionOAuthConnected.value ||
        props.credential?.masked_value === "connected" ||
        (props.credential?.masked_value?.startsWith("connected (") ?? false) ||
        props.credential?.masked_value === "Not connected"
      );
    }
    return !!notionToken.value.trim() || isEditing.value;
  } else if (type.value === "s3") {
    if (isEditing.value) {
      const hasKeyId = !!s3AccessKeyId.value.trim();
      const hasSecret = !!s3SecretAccessKey.value.trim();
      const hasBothOrNeitherKeys = hasKeyId === hasSecret;
      return hasBothOrNeitherKeys && !!s3Region.value.trim();
    }
    return (
      !!s3AccessKeyId.value.trim() &&
      !!s3SecretAccessKey.value.trim() &&
      !!s3Region.value.trim()
    );
  }
  return false;
});

const canTestSupabaseConnection = computed((): boolean => {
  if (type.value !== "supabase") {
    return false;
  }
  if (!!supabaseUrl.value.trim() && !!supabaseKey.value.trim()) {
    return true;
  }
  return isEditing.value && !!props.credential?.id;
});

const canTestLinearConnection = computed((): boolean => {
  if (type.value !== "linear") {
    return false;
  }
  if (linearAuthMode.value === "oauth") {
    return (
      linearOAuthConnected.value ||
      props.credential?.masked_value === "connected" ||
      !!linearConnectedCredential.value
    );
  }
  if (apiKey.value.trim()) {
    return true;
  }
  return isEditing.value && !!props.credential?.id;
});

const canTestJiraConnection = computed((): boolean => {
  if (type.value !== "jira") {
    return false;
  }
  return isJiraCredentialComplete({
    ...jiraForm.value,
    isEditing: isEditing.value && !!props.credential?.id,
    originalAuthMode: jiraOriginalAuthMode.value,
  });
});

function resetCodexOAuthState(): void {
  codexOAuthConfig.value = null;
}

function onCodexSignedIn(result: CodexSignInResult): void {
  codexOAuthConfig.value = result.config;
  codexSignedInAccount.value = result.accountId || "ChatGPT account";
}

function buildConfig(): CredentialConfig {
  if (type.value === "openai") {
    return { api_key: apiKey.value };
  } else if (type.value === "codex") {
    if (codexAuthMode.value === "chatgpt" && codexOAuthConfig.value) {
      return codexOAuthConfig.value as unknown as CredentialConfig;
    }
    return { access_token: codexAccessToken.value.trim(), auth_mode: "access_token" };
  } else if (type.value === "google") {
    return buildGoogleConfig(apiKey.value, googleForm.value, isEditing.value);
  } else if (type.value === "opencode") {
    return {
      api_key: apiKey.value.trim(),
      base_url: baseUrl.value.trim(),
    };
  } else if (type.value === "github") {
    return {
      api_key: apiKey.value,
      base_url: baseUrl.value.trim(),
    };
  } else if (type.value === "jira") {
    return buildJiraCredentialConfig(jiraForm.value);
  } else if (type.value === "sentry") {
    return {
      api_token: apiKey.value.trim(),
      base_url: baseUrl.value.trim(),
    };
  } else if (type.value === "linear") {
    return linearAuthMode.value === "oauth"
      ? {
          auth_mode: "oauth",
          client_id: linearClientId.value.trim(),
          client_secret: linearClientSecret.value.trim(),
        }
      : { api_key: apiKey.value.trim(), auth_mode: "api_key" };
  } else if (type.value === "elevenlabs") {
    return { api_key: apiKey.value };
  } else if (type.value === "custom") {
    return { base_url: baseUrl.value, api_key: apiKey.value };
  } else if (type.value === "bearer") {
    return { bearer_token: bearerToken.value };
  } else if (type.value === "header") {
    return { header_key: headerKey.value, header_value: headerValue.value };
  } else if (type.value === "telegram") {
    return {
      bot_token: telegramBotToken.value.trim(),
      secret_token: telegramSecretToken.value.trim() || undefined,
    };
  } else if (type.value === "imap") {
    return {
      imap_host: imapHost.value.trim(),
      imap_port: imapPort.value.trim(),
      imap_username: imapUsername.value.trim(),
      imap_password: imapPassword.value,
      imap_mailbox: imapMailbox.value.trim() || "INBOX",
      imap_use_ssl: imapUseSsl.value,
    };
  } else if (type.value === "smtp") {
    return {
      smtp_server: smtpServer.value,
      smtp_port: smtpPort.value,
      smtp_email: smtpEmail.value,
      smtp_password: smtpPassword.value,
      smtp_from: smtpFrom.value.trim(),
    };
  } else if (type.value === "redis") {
    return {
      redis_host: redisHost.value,
      redis_port: redisPort.value,
      redis_password: redisPassword.value,
      redis_db: redisDb.value,
    };
  } else if (type.value === "clickhouse") {
    return {
      host: clickhouseHost.value,
      port: Number(clickhousePort.value) || (clickhouseSecure.value ? 8443 : 8123),
      username: clickhouseUsername.value,
      password: clickhousePassword.value,
      database: clickhouseDatabase.value,
      secure: clickhouseSecure.value,
    };
  } else if (type.value === "qdrant") {
    return {
      qdrant_host: qdrantHost.value,
      qdrant_port: qdrantPort.value,
      qdrant_api_key: qdrantApiKey.value,
      openai_api_key: qdrantOpenaiApiKey.value,
    };
  } else if (type.value === "decision") {
    return {
      base_url: decisionBaseUrl.value.trim(),
      api_key: decisionApiKey.value.trim(),
    };
  } else if (type.value === "model_router") {
    return buildModelRouterConfig(modelRouterForm.value);
  } else if (type.value === "rag") {
    return {
      embedding_base_url: ragEmbeddingBaseUrl.value.trim(),
      embedding_api_key: ragEmbeddingApiKey.value.trim(),
      embedding_model: ragEmbeddingModel.value.trim(),
      embedding_dimensions: ragEmbeddingDimensions.value.trim(),
      embedding_request_dimensions: ragRequestDimensions.value,
      db_type: ragDbType.value,
      qdrant_host: ragDbType.value === "qdrant" ? ragQdrantHost.value.trim() : "",
      qdrant_port: ragDbType.value === "qdrant" ? ragQdrantPort.value.trim() : "6333",
      qdrant_api_key: ragDbType.value === "qdrant" ? ragQdrantApiKey.value.trim() : "",
    };
  } else if (type.value === "pgvector") {
    return {
      openai_api_key: pgvectorOpenaiApiKey.value,
    };
  } else if (type.value === "grist") {
    return {
      api_key: gristApiKey.value,
      server_url: gristServerUrl.value,
    };
  } else if (type.value === "rabbitmq") {
    return {
      rabbitmq_host: rabbitmqHost.value,
      rabbitmq_port: rabbitmqPort.value,
      rabbitmq_username: rabbitmqUsername.value,
      rabbitmq_password: rabbitmqPassword.value,
      rabbitmq_vhost: rabbitmqVhost.value,
    };
  } else if (type.value === "cohere") {
    return {
      api_key: cohereApiKey.value,
      base_url: cohereBaseUrl.value.trim(),
      model: cohereModel.value.trim(),
    };
  } else if (type.value === "slack_trigger") {
    return { signing_secret: signingSecret.value };
  } else if (type.value === "slack_bot") {
    return { bot_token: slackBotToken.value.trim(), signing_secret: signingSecret.value.trim() };
  } else if (type.value === "discord_trigger") {
    return { public_key: discordPublicKey.value.trim() };
  } else if (type.value === "flaresolverr") {
    return { flaresolverr_url: flaresolverrUrl.value };
  } else if (type.value === "browser_session") {
    const { address, cookies } = browserSession.value;
    const pasted = readCookieExport(cookies, address).cookies;
    return { base_url: address.trim(), ...(pasted.length > 0 ? { cookies: pasted } : {}) };
  } else if (type.value === "google_sheets") {
    return {
      client_id: gsClientId.value.trim(),
      client_secret: gsClientSecret.value.trim(),
    };
  } else if (type.value === "google_drive") {
    return {
      client_id: gdClientId.value.trim(),
      client_secret: gdClientSecret.value.trim(),
    };
  } else if (type.value === "google_meet") {
    return {
      client_id: gmClientId.value.trim(),
      client_secret: gmClientSecret.value.trim(),
    };
  } else if (type.value === "gmail") {
    return {
      client_id: gmailClientId.value.trim(),
      client_secret: gmailClientSecret.value.trim(),
    };
  } else if (isOutlookType(type.value) && outlookAuthMode.value === "ews") {
    return {
      auth_mode: "ews",
      ews_email: outlookEwsEmail.value.trim(),
      ews_username: outlookEwsUsername.value.trim(),
      ews_password: outlookEwsPassword.value,
      ews_server: outlookEwsServer.value.trim(),
    };
  } else if (isOutlookType(type.value)) {
    return {
      client_id: outlookClientId.value.trim(),
      client_secret: outlookClientSecret.value.trim(),
      tenant: outlookTenant.value.trim() || "common",
    };
  } else if (type.value === "bigquery") {
    return {
      client_id: bqClientId.value.trim(),
      client_secret: bqClientSecret.value.trim(),
    };
  } else if (type.value === "supabase") {
    return {
      supabase_url: supabaseUrl.value.trim(),
      supabase_key: supabaseKey.value.trim(),
      supabase_schema: supabaseSchema.value.trim() || "public",
    };
  } else if (type.value === "notion") {
    return notionAuthMode.value === "oauth"
      ? {
          auth_mode: "oauth",
          client_id: notionClientId.value.trim(),
          client_secret: notionClientSecret.value.trim(),
        }
      : { api_token: notionToken.value.trim() };
  } else if (type.value === "s3") {
    return {
      aws_access_key_id: s3AccessKeyId.value.trim(),
      aws_secret_access_key: s3SecretAccessKey.value.trim(),
      aws_region: s3Region.value.trim(),
      aws_session_token: s3SessionToken.value.trim(),
    };
  } else if (type.value === "slack") {
    return { webhook_url: webhookUrl.value.trim() };
  } else if (type.value === "discord") {
    return { webhook_url: webhookUrl.value.trim() };
  } else {
    return { webhook_url: webhookUrl.value.trim() };
  }
}

async function startGoogleDriveOAuth(): Promise<void> {
  if (!gdClientId.value.trim() || !gdClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  await gdOAuth.start(
    () => saveOAuthCredential("google_drive", gdOAuth),
    credentialsApi.googleDriveOAuthAuthorize,
  );
}

async function startGoogleMeetOAuth(): Promise<void> {
  if (!gmClientId.value.trim() || !gmClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  const authorize = credentialsApi.googleMeetOAuthAuthorize;
  if (!authorize) {
    error.value = "Open Heym to connect a Google Meet credential.";
    return;
  }
  await gmOAuth.start(
    () => saveOAuthCredential("google_meet", gmOAuth),
    authorize,
  );
}

async function startGmailOAuth(): Promise<void> {
  if (!gmailClientId.value.trim() || !gmailClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  const authorize = credentialsApi.gmailOAuthAuthorize;
  if (!authorize) {
    error.value = "Open Heym to connect a Gmail credential.";
    return;
  }
  await gmailOAuth.start(() => saveOAuthCredential("gmail", gmailOAuth), authorize);
}

async function startOutlookOAuth(): Promise<void> {
  if (!outlookClientId.value.trim() || !outlookClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  const outlookType = type.value === "outlook_calendar" ? "outlook_calendar" : "outlook";
  const authorize = outlookType === "outlook_calendar"
    ? credentialsApi.outlookCalendarOAuthAuthorize
    : credentialsApi.outlookOAuthAuthorize;
  if (!authorize) {
    error.value = "Open Heym to connect an Outlook credential.";
    return;
  }
  await outlookOAuth.start(() => saveOAuthCredential(outlookType, outlookOAuth), authorize);
}

async function startGoogleSheetsOAuth(): Promise<void> {
  if (!gsClientId.value.trim() || !gsClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  await gsOAuth.start(
    () => saveOAuthCredential("google_sheets", gsOAuth),
    credentialsApi.googleSheetsOAuthAuthorize,
  );
}

async function startBigQueryOAuth(): Promise<void> {
  if (!bqClientId.value.trim() || !bqClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }

  await bqOAuth.start(
    () => saveOAuthCredential("bigquery", bqOAuth),
    credentialsApi.bigQueryOAuthAuthorize,
  );
}

async function testSupabaseConnection(): Promise<void> {
  if (!canTestSupabaseConnection.value) {
    error.value = "Enter Project URL and API Key to test the connection.";
    return;
  }

  supabaseTesting.value = true;
  supabaseTestSuccess.value = null;
  supabaseTestMessage.value = "";
  error.value = "";

  try {
    const result = await credentialsApi.testConnection({
      type: "supabase",
      config: {
        supabase_url: supabaseUrl.value.trim(),
        supabase_key: supabaseKey.value.trim(),
        supabase_schema: supabaseSchema.value.trim() || "public",
      },
      credential_id: isEditing.value ? props.credential?.id : undefined,
    });
    supabaseTestSuccess.value = result.success;
    supabaseTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    supabaseTestSuccess.value = false;
    supabaseTestMessage.value = message;
    error.value = message;
  } finally {
    supabaseTesting.value = false;
  }
}

async function testLinearConnection(): Promise<void> {
  const connectedCredentialId =
    props.credential?.id || linearConnectedCredential.value?.id;
  if (!canTestLinearConnection.value) {
    error.value =
      linearAuthMode.value === "oauth"
        ? "Connect Linear OAuth before testing the connection."
        : "Enter an API key to test the connection.";
    return;
  }

  linearTesting.value = true;
  linearTestSuccess.value = null;
  linearTestMessage.value = "";
  error.value = "";

  try {
    const result = await credentialsApi.testConnection({
      type: "linear",
      config:
        linearAuthMode.value === "oauth"
          ? { auth_mode: "oauth" }
          : { api_key: apiKey.value.trim(), auth_mode: "api_key" },
      credential_id:
        linearAuthMode.value === "oauth"
          ? connectedCredentialId
          : isEditing.value
            ? props.credential?.id
            : undefined,
    });
    linearTestSuccess.value = result.success;
    linearTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    linearTestSuccess.value = false;
    linearTestMessage.value = message;
    error.value = message;
  } finally {
    linearTesting.value = false;
  }
}

async function testJiraConnection(): Promise<void> {
  if (!canTestJiraConnection.value) {
    error.value = jiraIncompleteMessage(jiraForm.value);
    return;
  }

  jiraTesting.value = true;
  jiraTestSuccess.value = null;
  jiraTestMessage.value = "";
  error.value = "";

  try {
    const result = await credentialsApi.testConnection({
      type: "jira",
      config: buildJiraCredentialConfig(jiraForm.value),
      credential_id: isEditing.value ? props.credential?.id : undefined,
    });
    jiraTestSuccess.value = result.success;
    jiraTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    jiraTestSuccess.value = false;
    jiraTestMessage.value = message;
    error.value = message;
  } finally {
    jiraTesting.value = false;
  }
}

async function testNotionConnection(): Promise<void> {
  const connectedCredentialId =
    props.credential?.id || notionConnectedCredential.value?.id;
  if (
    notionAuthMode.value === "token" &&
    !notionToken.value.trim() &&
    !connectedCredentialId
  ) {
    error.value = "Enter an integration token to test the connection.";
    return;
  }
  notionTesting.value = true;
  notionTestSuccess.value = null;
  notionTestMessage.value = "";
  error.value = "";
  try {
    const result = await credentialsApi.testConnection({
      type: "notion",
      config:
        notionAuthMode.value === "oauth"
          ? { auth_mode: "oauth" }
          : { api_token: notionToken.value.trim() },
      credential_id: connectedCredentialId,
    });
    notionTestSuccess.value = result.success;
    notionTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    notionTestSuccess.value = false;
    notionTestMessage.value = message;
    error.value = message;
  } finally {
    notionTesting.value = false;
  }
}

async function testRagConnection(): Promise<void> {
  if (!ragEmbeddingBaseUrl.value.trim() || !ragEmbeddingModel.value.trim()) {
    ragTestSuccess.value = false;
    ragTestMessage.value =
      "Enter an embedding base URL and model to test the connection.";
    return;
  }
  ragTesting.value = true;
  ragTestSuccess.value = null;
  ragTestMessage.value = "";
  error.value = "";
  try {
    const result = await credentialsApi.testConnection({
      type: "rag",
      config: {
        embedding_base_url: ragEmbeddingBaseUrl.value.trim(),
        embedding_api_key: ragEmbeddingApiKey.value.trim(),
        embedding_model: ragEmbeddingModel.value.trim(),
        embedding_dimensions: ragEmbeddingDimensions.value.trim(),
        embedding_request_dimensions: ragRequestDimensions.value,
      },
      credential_id: isEditing.value ? props.credential?.id : undefined,
    });
    // The result is shown inline next to the button, so it is deliberately not
    // mirrored into `error`, which is reserved for save failures.
    ragTestSuccess.value = result.success;
    ragTestMessage.value = result.message;
  } catch (err) {
    ragTestSuccess.value = false;
    ragTestMessage.value =
      err instanceof Error ? err.message : "Connection test failed";
  } finally {
    ragTesting.value = false;
  }
}

async function testDecisionConnection(): Promise<void> {
  if (!decisionBaseUrl.value.trim()) {
    error.value = "Enter a base URL to test the connection.";
    return;
  }
  decisionTesting.value = true;
  decisionTestSuccess.value = null;
  decisionTestMessage.value = "";
  error.value = "";
  try {
    const result = await credentialsApi.testConnection({
      type: "decision",
      config: {
        base_url: decisionBaseUrl.value.trim(),
        // Blank means "use the stored key" when editing an existing credential.
        api_key: decisionApiKey.value.trim(),
        // The credential holds no model; the node does. Name one for the probe.
        model: decisionTestModel.value.trim() || "jev-latest",
      },
      credential_id: isEditing.value ? props.credential?.id : undefined,
    });
    decisionTestSuccess.value = result.success;
    decisionTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    decisionTestSuccess.value = false;
    decisionTestMessage.value = message;
    error.value = message;
  } finally {
    decisionTesting.value = false;
  }
}

async function testSentryConnection(): Promise<void> {
  if (!apiKey.value.trim() && !isEditing.value) {
    error.value = "Enter a Sentry auth token to test the connection.";
    return;
  }
  sentryTesting.value = true;
  sentryTestSuccess.value = null;
  sentryTestMessage.value = "";
  error.value = "";
  try {
    const result = await credentialsApi.testConnection({
      type: "sentry",
      config: {
        api_token: apiKey.value.trim(),
        base_url: baseUrl.value.trim(),
      },
      credential_id: isEditing.value ? props.credential?.id : undefined,
    });
    sentryTestSuccess.value = result.success;
    sentryTestMessage.value = result.message;
    if (!result.success) {
      error.value = result.message;
    }
  } catch (err) {
    const message = err instanceof Error ? err.message : "Connection test failed";
    sentryTestSuccess.value = false;
    sentryTestMessage.value = message;
    error.value = message;
  } finally {
    sentryTesting.value = false;
  }
}

const notionWorkspaceName = computed((): string => {
  const fromCredential =
    props.credential?.public_fields?.workspace_name ||
    notionConnectedCredential.value?.public_fields?.workspace_name;
  if (fromCredential) {
    return fromCredential;
  }
  const masked = props.credential?.masked_value || "";
  const match = masked.match(/^connected \((.+)\)$/);
  return match?.[1]?.trim() ?? "";
});

const notionOAuthStatusLabel = computed((): string => {
  if (notionOAuthConnected.value) {
    return notionWorkspaceName.value
      ? `Connected to ${notionWorkspaceName.value}`
      : "Connected";
  }
  if (isEditing.value && props.credential?.masked_value === "Not connected") {
    return "Not connected";
  }
  return "";
});

const linearOAuthStatusLabel = computed((): string => {
  if (linearOAuthConnected.value) {
    return "Connected";
  }
  if (isEditing.value && props.credential?.masked_value === "Not connected") {
    return "Not connected";
  }
  return "";
});

async function startLinearOAuth(): Promise<void> {
  if (!linearClientId.value.trim() || !linearClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }
  await linearOAuth.start(
    () => saveOAuthCredential("linear", linearOAuth),
    credentialsApi.linearOAuthAuthorize,
  );
}

async function startNotionOAuth(): Promise<void> {
  if (!notionClientId.value.trim() || !notionClientSecret.value.trim()) {
    error.value = "Enter Client ID and Client Secret before connecting.";
    return;
  }
  if (!name.value.trim()) {
    error.value = "Enter a name for this credential before connecting.";
    return;
  }
  await notionOAuth.start(
    () => saveOAuthCredential("notion", notionOAuth),
    credentialsApi.notionOAuthAuthorize,
  );
}

async function handleSave(): Promise<void> {
  if (!isValid.value) return;
  // A vault entry that was typed and not saved yet would be lost with the dialog.
  if (browserVault.value && !(await browserVault.value.savePending())) return;

  saving.value = true;
  error.value = "";

  try {
    let saved: Credential;

    if (isEditing.value && props.credential) {
      const updateData: { name?: string; config?: CredentialConfig } = {};

      if (name.value !== props.credential.name) {
        updateData.name = name.value;
      }

      const headerKeyChanged =
        headerKey.value.trim() !==
        (props.credential.public_fields?.header_key ?? props.credential.header_key ?? "");
      const smtpFromChanged =
        type.value === "smtp" &&
        smtpFrom.value.trim() !== (props.credential.public_fields?.smtp_from ?? "");
      const optionalBaseUrlChanged =
        (type.value === "opencode" ||
          type.value === "github" ||
          type.value === "sentry") &&
        baseUrl.value.trim() !== (props.credential.public_fields?.base_url ?? "");
      // OAuth configs are managed by their callbacks after connection.
      const hasConfigChange =
        type.value !== "google_sheets" &&
        type.value !== "google_drive" &&
        type.value !== "google_meet" &&
        type.value !== "gmail" &&
        !(isOutlookType(type.value) && !outlookEwsMode.value) &&
        type.value !== "bigquery" &&
        !(type.value === "linear" && linearAuthMode.value === "oauth") &&
        !(type.value === "notion" && notionAuthMode.value === "oauth") &&
        (outlookEwsMode.value ||
          apiKey.value.trim() ||
          codexAccessToken.value.trim() ||
          !!codexOAuthConfig.value ||
          baseUrl.value.trim() ||
          bearerToken.value.trim() ||
          headerKeyChanged ||
          headerValue.value.trim() ||
          telegramBotToken.value.trim() ||
          telegramSecretToken.value.trim() ||
          webhookUrl.value.trim() ||
          signingSecret.value.trim() ||
          slackBotToken.value.trim() ||
          discordPublicKey.value.trim() ||
          imapHost.value.trim() ||
          imapPort.value.trim() ||
          imapUsername.value.trim() ||
          imapPassword.value.trim() ||
          (imapMailbox.value.trim() && imapMailbox.value.trim() !== "INBOX") ||
          !imapUseSsl.value ||
          smtpServer.value.trim() ||
          smtpPort.value.trim() ||
          smtpEmail.value.trim() ||
          smtpFromChanged ||
          optionalBaseUrlChanged ||
          (type.value === "google" &&
            hasGoogleEndpointChange(googleForm.value, props.credential.public_fields)) ||
          smtpPassword.value.trim() ||
          redisHost.value.trim() ||
          redisPort.value.trim() ||
          redisPassword.value.trim() ||
          redisDb.value.trim() ||
          qdrantHost.value.trim() ||
          qdrantPort.value.trim() ||
          qdrantApiKey.value.trim() ||
          qdrantOpenaiApiKey.value.trim() ||
          pgvectorOpenaiApiKey.value.trim() ||
          // RAG fields are prefilled from public_fields, so the config is always
          // resent; the backend keeps stored secrets when their inputs are blank.
          type.value === "rag" ||
          // Same as RAG: base_url is prefilled from public_fields, and the backend
          // keeps the stored API key when the input is blank.
          type.value === "decision" ||
          gristApiKey.value.trim() ||
          gristServerUrl.value.trim() ||
          rabbitmqHost.value.trim() ||
          rabbitmqPort.value.trim() ||
          rabbitmqUsername.value.trim() ||
          rabbitmqPassword.value.trim() ||
          rabbitmqVhost.value.trim() ||
          (type.value === "s3" && hasS3CredentialConfigChange.value) ||
          (type.value === "supabase" && hasSupabaseCredentialConfigChange.value) ||
          notionToken.value.trim() ||
          cohereApiKey.value.trim() ||
          (type.value === "cohere" &&
            (cohereBaseUrl.value.trim() !== cohereStoredBaseUrl.value ||
              cohereModel.value.trim() !== cohereStoredModel.value)) ||
          flaresolverrUrl.value.trim() ||
          // The address is prefilled, and blank cookies keep the saved ones.
          type.value === "browser_session" ||
          clickhouseHost.value.trim() ||
          clickhousePort.value.trim() ||
          clickhouseUsername.value.trim() ||
          clickhousePassword.value.trim() ||
          clickhouseDatabase.value.trim());

      if (hasConfigChange) {
        updateData.config = buildConfig();
      }

      if (Object.keys(updateData).length > 0) {
        saved = await credentialsApi.update(props.credential.id, updateData);
      } else {
        saved = props.credential;
      }
    } else if (type.value === "google_sheets" && gsConnectedCredential.value) {
      // Credential was already created and tokens stored by the OAuth callback
      saved = gsConnectedCredential.value;
    } else if (type.value === "google_drive" && gdConnectedCredential.value) {
      // Credential was already created and tokens stored by the OAuth callback
      saved = gdConnectedCredential.value;
    } else if (type.value === "google_meet" && gmConnectedCredential.value) {
      // Credential was already created and tokens stored by the OAuth callback
      saved = gmConnectedCredential.value;
    } else if (type.value === "gmail" && gmailConnectedCredential.value) {
      saved = gmailConnectedCredential.value;
    } else if (isOutlookType(type.value) && !outlookEwsMode.value && outlookConnectedCredential.value) {
      saved = outlookConnectedCredential.value;
    } else if (type.value === "bigquery" && bqConnectedCredential.value) {
      saved = bqConnectedCredential.value;
    } else if (type.value === "notion" && notionConnectedCredential.value) {
      saved = notionConnectedCredential.value;
    } else if (
      type.value === "linear" &&
      linearAuthMode.value === "oauth" &&
      linearConnectedCredential.value
    ) {
      saved = linearConnectedCredential.value;
    } else {
      saved = await credentialsApi.create({
        name: name.value,
        type: type.value,
        config: buildConfig(),
      });
    }

    emit("saved", saved);
    emit("close");
  } catch (err) {
    error.value = credentialSaveErrorMessage(err);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <Dialog
    :open="open"
    :title="isEditing ? 'Edit Credential' : 'New Credential'"
    :size="type === 'model_router' ? '3xl' : undefined"
    @close="emit('close')"
  >
    <form
      class="space-y-4"
      @submit.prevent="handleSave"
    >
      <p
        v-if="credential?.unreadable"
        data-testid="credential-unreadable-note"
        class="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
      >
        This credential's value was stored with an encryption key this instance no longer has.
        Enter the whole value again to replace it; workflows that use it keep working once it's saved.
      </p>
      <div class="space-y-2">
        <Label for="cred-name">Name</Label>
        <Input
          id="cred-name"
          v-model="name"
          placeholder="my-api-key"
          :disabled="saving"
        />
        <p
          v-if="type === 'browser_session'"
          class="text-xs text-muted-foreground"
        >
          Call it in Chat as <code class="bg-muted px-1 rounded">@{{ name || 'name' }}</code>
        </p>
        <p
          v-else-if="type !== 'codex'"
          class="text-xs text-muted-foreground"
        >
          Access via: <code class="bg-muted px-1 rounded">${{ `credentials.${name || 'name'}` }}</code>
        </p>
        <p
          v-else
          class="text-xs text-muted-foreground"
        >
          Codex tokens are only exposed to the isolated Codex runner.
        </p>
      </div>

      <div
        v-if="!isEditing && typeOptions.length > 1"
        class="space-y-2"
      >
        <Label for="cred-type">Type</Label>
        <SearchableSelect
          id="cred-type"
          :model-value="type"
          :options="typeOptions"
          placeholder="Select credential type..."
          search-placeholder="Search credential types..."
          empty-text="No credential types found."
          :disabled="saving"
          @update:model-value="type = ($event || typeOptions[0].value) as CredentialType"
        />
        <p class="text-xs text-muted-foreground">
          {{ CREDENTIAL_TYPE_DESCRIPTIONS[type] }}
        </p>
      </div>

      <GoogleEndpointFields
        v-if="type === 'google'"
        v-model:form="googleForm"
        :disabled="saving"
      />

      <div
        v-if="type === 'openai' || type === 'google' || type === 'github' || type === 'sentry' || type === 'elevenlabs' || type === 'opencode'"
        class="space-y-2"
      >
        <Label for="cred-api-key">API Key</Label>
        <div class="relative">
          <Input
            id="cred-api-key"
            v-model="apiKey"
            :type="showApiKey ? 'text' : 'password'"
            :placeholder="isEditing ? '••••••• (re-enter to update)' : (type === 'github' ? 'github_pat_... or ghp_...' : type === 'sentry' ? 'sntrys_... or sentry auth token' : type === 'opencode' ? 'OpenCode Go gateway API key' : type === 'google' ? 'Google API key' : 'sk-...')"
            :disabled="saving"
            class="pr-10"
          />
          <button
            type="button"
            class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            @click="showApiKey = !showApiKey"
          >
            <EyeOff
              v-if="showApiKey"
              class="w-4 h-4"
            />
            <Eye
              v-else
              class="w-4 h-4"
            />
          </button>
        </div>
        <p
          v-if="type === 'elevenlabs'"
          class="text-xs text-muted-foreground"
        >
          Grant this API key the <strong>Text to Speech</strong>,
          <strong>Speech to Text</strong>, and <strong>Voices</strong> permissions in your
          ElevenLabs account.
        </p>
        <p
          v-else-if="type === 'google' && googleForm.endpoint === 'agent_platform'"
          class="text-xs text-muted-foreground"
        >
          Use a Google Cloud API key that is bound to a service account with access to Agent
          Platform. A key from Google AI Studio does not work here.
        </p>
        <p
          v-else-if="type === 'github'"
          class="text-xs text-muted-foreground"
        >
          Use a GitHub personal access token. Fine-grained PATs are recommended. This credential currently targets PAT-based auth, not GitHub App installation flows.
        </p>
        <p
          v-else-if="type === 'sentry'"
          class="text-xs text-muted-foreground"
        >
          Use a Sentry auth token with access to the organizations and projects you want to automate.
        </p>
        <p
          v-else-if="type === 'opencode'"
          class="text-xs text-muted-foreground"
        >
          Use an OpenCode Go gateway API key from
          <code>opencode.ai/go</code>. The OpenCode Go node runs the OpenCode CLI in an isolated
          container; git/GitHub operations use a separate GitHub credential.
        </p>
      </div>

      <template v-if="type === 'codex'">
        <div class="space-y-2">
          <Label>Authentication</Label>
          <Select
            :model-value="codexAuthMode"
            :options="[
              { value: 'chatgpt', label: 'Sign in with ChatGPT (subscription, no API cost)' },
              { value: 'access_token', label: 'Access token' },
            ]"
            :disabled="saving"
            @update:model-value="codexAuthMode = $event as 'chatgpt' | 'access_token'"
          />
        </div>

        <div
          v-if="codexAuthMode === 'chatgpt'"
          class="space-y-2"
        >
          <div
            v-if="codexOAuthConfig || (isEditing && codexSignedInAccount)"
            class="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-600 dark:text-emerald-400"
          >
            Connected to ChatGPT{{ codexSignedInAccount ? ` (${codexSignedInAccount})` : "" }}.
            <template v-if="isEditing && !codexOAuthConfig">
              Sign in again only if you need to reconnect.
            </template>
          </div>

          <CodexChatGptSignIn
            :saving="saving"
            :connected="!!codexOAuthConfig || !!codexSignedInAccount"
            @signed-in="onCodexSignedIn"
          />
        </div>

        <div
          v-else
          class="space-y-2"
        >
          <Label for="cred-codex-access-token">Access Token</Label>
          <div class="relative">
            <Input
              id="cred-codex-access-token"
              v-model="codexAccessToken"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Codex access token'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Paste a ChatGPT/Codex access token. API keys are intentionally not accepted for this
            credential type.
          </p>
        </div>
      </template>

      <JiraCredentialFields
        v-if="type === 'jira'"
        v-model:email="jiraEmail"
        v-model:secret="apiKey"
        v-model:base-url="baseUrl"
        v-model:deployment="jiraDeployment"
        v-model:api-version="jiraApiVersion"
        v-model:auth-mode="jiraAuthMode"
        :saving="saving"
        :is-editing="isEditing"
        :testing="jiraTesting"
        :can-test="canTestJiraConnection"
        :test-success="jiraTestSuccess"
        :test-message="jiraTestMessage"
        @test="testJiraConnection"
      />

      <template v-if="type === 'linear'">
        <div class="space-y-2">
          <Label>Authentication</Label>
          <Select
            v-model="linearAuthMode"
            :options="[
              { value: 'api_key', label: 'Personal API Key' },
              { value: 'oauth', label: 'OAuth2' },
            ]"
            :disabled="saving || linearOAuthConnecting"
          />
        </div>

        <div
          v-if="linearAuthMode === 'api_key'"
          class="space-y-2"
        >
          <Label for="cred-linear-api-key">API Key</Label>
          <div class="relative">
            <Input
              id="cred-linear-api-key"
              v-model="apiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'lin_api_...'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Create a personal API key in Linear under Settings → Security & Access → Personal API keys.
          </p>
        </div>

        <template v-if="linearAuthMode === 'oauth'">
          <div class="space-y-2">
            <Label for="cred-linear-client-id">OAuth Client ID</Label>
            <Input
              id="cred-linear-client-id"
              v-model="linearClientId"
              placeholder="Linear OAuth client ID"
              :disabled="saving || linearOAuthConnecting"
            />
          </div>
          <div class="space-y-2">
            <Label for="cred-linear-client-secret">OAuth Client Secret</Label>
            <Input
              id="cred-linear-client-secret"
              v-model="linearClientSecret"
              type="password"
              placeholder="Linear OAuth client secret"
              :disabled="saving || linearOAuthConnecting"
            />
          </div>
          <div class="flex items-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="linearOAuthConnecting"
              :disabled="saving || linearOAuthConnecting || !linearClientId.trim() || !linearClientSecret.trim() || (linearOAuthConnected && !isEditing)"
              @click="startLinearOAuth"
            >
              {{ linearOAuthConnected ? (isEditing ? "Reconnect" : "Connected") : "Connect" }}
            </Button>
            <span
              v-if="linearOAuthStatusLabel"
              class="text-xs"
              :class="linearOAuthConnected ? 'text-emerald-600' : 'text-muted-foreground'"
            >
              {{ linearOAuthStatusLabel }}
            </span>
          </div>
          <OAuthAuthorizeLink
            v-if="linearOAuth.authUrl.value && !linearOAuthConnected"
            :auth-url="linearOAuth.authUrl.value"
            @open="linearOAuth.openAuthPage()"
          />
          <p class="text-xs text-muted-foreground">
            Register
            <code>/api/credentials/linear/oauth/callback</code>
            in your Linear OAuth application.
          </p>
        </template>

        <div
          v-if="linearAuthMode === 'api_key' || linearOAuthConnected"
          class="flex items-center gap-3"
        >
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="linear-test-connection-button"
            :loading="linearTesting"
            :disabled="saving || linearTesting || !canTestLinearConnection"
            @click="testLinearConnection"
          >
            Test Connection
          </Button>
          <p
            v-if="linearTestMessage"
            class="text-xs"
            :class="linearTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ linearTestMessage }}
          </p>
        </div>
      </template>

      <div
        v-if="type === 'opencode'"
        class="space-y-2"
      >
        <Label for="cred-opencode-base-url">Gateway Base URL (Optional)</Label>
        <Input
          id="cred-opencode-base-url"
          v-model="baseUrl"
          placeholder="https://opencode.ai/zen/go/v1"
          :disabled="saving"
        />
        <p class="text-xs text-muted-foreground">
          Leave empty for the OpenCode Go gateway (<code>https://opencode.ai/zen/go/v1</code>).
          Override only for a self-hosted or proxied gateway.
        </p>
      </div>

      <div
        v-if="type === 'github'"
        class="space-y-2"
      >
        <Label for="cred-github-base-url">GitHub API Base URL (Optional)</Label>
        <Input
          id="cred-github-base-url"
          v-model="baseUrl"
          placeholder="https://github.example.com/api/v3"
          :disabled="saving"
        />
        <p class="text-xs text-muted-foreground">
          Leave empty for GitHub.com. For GitHub Enterprise Server, enter the full REST API
          endpoint, including <code>/api/v3</code> (for example,
          <code>https://github.example.com/api/v3</code>), not the web UI URL.
        </p>
      </div>

      <template v-if="type === 'sentry'">
        <div class="space-y-2">
          <Label for="cred-sentry-base-url">Sentry Base URL (Optional)</Label>
          <Input
            id="cred-sentry-base-url"
            v-model="baseUrl"
            placeholder="https://sentry.io"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Leave empty for Sentry SaaS. For self-hosted Sentry, enter the root URL, not
            the <code>/api/0</code> path.
          </p>
        </div>

        <div class="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="sentry-test-connection-button"
            :loading="sentryTesting"
            :disabled="saving || sentryTesting || (!apiKey.trim() && !isEditing)"
            @click="testSentryConnection"
          >
            Test Connection
          </Button>
          <p
            v-if="sentryTestMessage"
            class="text-xs"
            :class="sentryTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ sentryTestMessage }}
          </p>
        </div>
      </template>

      <template v-if="type === 'custom'">
        <div class="space-y-2">
          <Label for="cred-base-url">Base URL</Label>
          <Input
            id="cred-base-url"
            v-model="baseUrl"
            placeholder="https://api.example.com"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            OpenAI-compatible API endpoint
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-custom-key">API Key</Label>
          <div class="relative">
            <Input
              id="cred-custom-key"
              v-model="apiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'your-api-key'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
        </div>
      </template>

      <div
        v-if="type === 'bearer'"
        class="space-y-2"
      >
        <Label for="cred-bearer-token">Bearer Token</Label>
        <div class="relative">
          <Input
            id="cred-bearer-token"
            v-model="bearerToken"
            :type="showApiKey ? 'text' : 'password'"
            :placeholder="isEditing ? '••••••• (re-enter to update)' : 'your-token-here'"
            :disabled="saving"
            class="pr-10"
          />
          <button
            type="button"
            class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            @click="showApiKey = !showApiKey"
          >
            <EyeOff
              v-if="showApiKey"
              class="w-4 h-4"
            />
            <Eye
              v-else
              class="w-4 h-4"
            />
          </button>
        </div>
        <p class="text-xs text-muted-foreground">
          Token will be sent as: Authorization: Bearer &lt;token&gt;
        </p>
      </div>

      <template v-if="type === 'header'">
        <div class="space-y-2">
          <Label for="cred-header-key">Header Key</Label>
          <Input
            id="cred-header-key"
            v-model="headerKey"
            placeholder="X-API-Key"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            HTTP header name (e.g., X-API-Key, X-Custom-Header)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-header-value">Header Value</Label>
          <div class="relative">
            <Input
              id="cred-header-value"
              v-model="headerValue"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'your-value-here'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Header value as-is (sent exactly as entered)
          </p>
        </div>
      </template>

      <template v-if="type === 'telegram'">
        <div class="space-y-2">
          <Label for="cred-telegram-bot-token">Bot Token</Label>
          <div class="relative">
            <Input
              id="cred-telegram-bot-token"
              v-model="telegramBotToken"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : '123456789:AA...'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Bot token from BotFather. Used for both webhook triggers and outbound messages.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-telegram-secret-token">Webhook Secret Token</Label>
          <Input
            id="cred-telegram-secret-token"
            v-model="telegramSecretToken"
            :placeholder="isEditing ? '(re-enter to update; leave blank to keep)' : 'Required for Telegram Trigger webhooks'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Required for Telegram Trigger webhooks — Heym rejects incoming webhooks unless this token is set and matches the <code>x-telegram-bot-api-secret-token</code> header. Optional only for outbound-only bots. Leave blank while editing to keep the existing token.
          </p>
        </div>
      </template>

      <template v-if="type === 'slack'">
        <div class="space-y-2">
          <Label for="cred-slack-webhook">Webhook URL</Label>
          <Input
            id="cred-slack-webhook"
            v-model="webhookUrl"
            placeholder="https://hooks.slack.com/services/..."
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Slack incoming webhook URL for the workspace.
          </p>
        </div>
      </template>

      <template v-if="type === 'discord'">
        <div class="space-y-2">
          <Label for="cred-discord-webhook">Webhook URL</Label>
          <Input
            id="cred-discord-webhook"
            v-model="webhookUrl"
            placeholder="https://discord.com/api/webhooks/..."
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Discord incoming webhook URL from channel Integrations → Webhooks.
          </p>
        </div>
      </template>

      <template v-if="type === 'slack_trigger'">
        <div class="space-y-2">
          <Label for="cred-slack-signing-secret">Signing Secret</Label>
          <Input
            id="cred-slack-signing-secret"
            v-model="signingSecret"
            type="password"
            :placeholder="isEditing ? '(re-enter to update)' : 'Paste your Slack Signing Secret'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Found in your Slack App → Basic Information → App Credentials → Signing Secret.
          </p>
        </div>
      </template>

      <SlackBotCredentialFields
        v-if="type === 'slack_bot'"
        v-model:bot-token="slackBotToken"
        v-model:signing-secret="signingSecret"
        :credential-id="props.credential?.id ?? ''"
        :public-base-url="props.credential?.public_fields?.public_base_url ?? ''"
        :disabled="saving"
      />

      <template v-if="type === 'discord_trigger'">
        <div class="space-y-2">
          <Label for="cred-discord-public-key">Application Public Key</Label>
          <Input
            id="cred-discord-public-key"
            v-model="discordPublicKey"
            :placeholder="isEditing ? '(re-enter to update)' : 'Paste your Discord Application Public Key'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Found in the Discord Developer Portal → your application → General Information → Public Key.
          </p>
        </div>
      </template>

      <template v-if="type === 'imap'">
        <div class="space-y-2">
          <Label for="cred-imap-host">IMAP Host</Label>
          <Input
            id="cred-imap-host"
            v-model="imapHost"
            :placeholder="isEditing ? '(re-enter to update)' : 'imap.gmail.com'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            IMAP server hostname for the inbox you want to poll.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-imap-port">IMAP Port</Label>
          <Input
            id="cred-imap-port"
            v-model="imapPort"
            placeholder="993"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Port 993 is typical for SSL/TLS. Use 143 only if your server requires non-SSL IMAP.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-imap-username">Username / Email</Label>
          <Input
            id="cred-imap-username"
            v-model="imapUsername"
            :placeholder="isEditing ? '(re-enter to update)' : 'team@example.com'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Account used to sign in to the mailbox.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-imap-password">Password / App Password</Label>
          <div class="relative">
            <Input
              id="cred-imap-password"
              v-model="imapPassword"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'your-app-password'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Use an app password when your email provider requires one for IMAP access.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-imap-mailbox">Mailbox</Label>
          <Input
            id="cred-imap-mailbox"
            v-model="imapMailbox"
            placeholder="INBOX"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Folder to monitor. Leave as <code>INBOX</code> for the primary mailbox.
          </p>
        </div>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center gap-2">
            <input
              id="cred-imap-use-ssl"
              v-model="imapUseSsl"
              type="checkbox"
              class="h-4 w-4 rounded border-input bg-background"
              :disabled="saving"
            >
            <Label
              for="cred-imap-use-ssl"
              class="text-sm font-normal"
            >
              Use SSL / TLS
            </Label>
          </div>
          <p class="text-xs text-muted-foreground">
            Recommended for almost all providers. Disable only for legacy self-hosted IMAP servers.
          </p>
        </div>
      </template>

      <template v-if="type === 'smtp'">
        <div class="space-y-2">
          <Label for="cred-smtp-server">SMTP Server</Label>
          <Input
            id="cred-smtp-server"
            v-model="smtpServer"
            :placeholder="isEditing ? '(re-enter to update)' : 'smtp.gmail.com'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            SMTP server hostname (e.g., smtp.gmail.com, smtp.office365.com)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-smtp-port">SMTP Port</Label>
          <Input
            id="cred-smtp-port"
            v-model="smtpPort"
            placeholder="587"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Usually 587 for TLS, 465 for SSL
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-smtp-email">Email Address</Label>
          <Input
            id="cred-smtp-email"
            v-model="smtpEmail"
            :placeholder="isEditing ? '(re-enter to update)' : 'your-email@gmail.com'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Username the SMTP server signs in with
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-smtp-from">From</Label>
          <Input
            id="cred-smtp-from"
            v-model="smtpFrom"
            placeholder="Leave blank to send as the username above"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Optional visible sender. The server still signs in as the username above, so that
            account has to be allowed to send as this address (in Gmail, Send mail as).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-smtp-password">Password / App Password</Label>
          <div class="relative">
            <Input
              id="cred-smtp-password"
              v-model="smtpPassword"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'your-app-password'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            For Gmail, use an App Password instead of your account password
          </p>
        </div>
      </template>

      <template v-if="type === 'redis'">
        <div class="space-y-2">
          <Label for="cred-redis-host">Host</Label>
          <Input
            id="cred-redis-host"
            v-model="redisHost"
            :placeholder="isEditing ? '(re-enter to update)' : 'localhost'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Redis server hostname (e.g., localhost, redis.example.com)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-redis-port">Port</Label>
          <Input
            id="cred-redis-port"
            v-model="redisPort"
            placeholder="6379"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Redis port (default: 6379)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-redis-password">Password</Label>
          <div class="relative">
            <Input
              id="cred-redis-password"
              v-model="redisPassword"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : '(optional)'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Leave empty if Redis has no authentication
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-redis-db">Database Index</Label>
          <Input
            id="cred-redis-db"
            v-model="redisDb"
            placeholder="0"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Redis database number (default: 0)
          </p>
        </div>
      </template>

      <template v-if="type === 'clickhouse'">
        <div class="space-y-2">
          <Label for="cred-clickhouse-host">Host</Label>
          <Input
            id="cred-clickhouse-host"
            v-model="clickhouseHost"
            :placeholder="isEditing ? '(re-enter to update)' : 'your-instance.clickhouse.cloud'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            ClickHouse HTTP host (without scheme), e.g. your-instance.clickhouse.cloud
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-clickhouse-port">Port</Label>
          <Input
            id="cred-clickhouse-port"
            v-model="clickhousePort"
            placeholder="8443"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            HTTP interface port (8443 for HTTPS, 8123 for HTTP)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-clickhouse-username">Username</Label>
          <Input
            id="cred-clickhouse-username"
            v-model="clickhouseUsername"
            placeholder="default"
            :disabled="saving"
          />
        </div>

        <div class="space-y-2">
          <Label for="cred-clickhouse-password">Password</Label>
          <div class="relative">
            <Input
              id="cred-clickhouse-password"
              v-model="clickhousePassword"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : '(optional)'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
        </div>

        <div class="space-y-2">
          <Label for="cred-clickhouse-database">Database</Label>
          <Input
            id="cred-clickhouse-database"
            v-model="clickhouseDatabase"
            placeholder="default"
            :disabled="saving"
          />
        </div>

        <div class="space-y-2">
          <label class="flex items-center gap-2 text-sm text-muted-foreground">
            <input
              type="checkbox"
              class="rounded border-input"
              :checked="clickhouseSecure"
              :disabled="saving"
              @change="clickhouseSecure = ($event.target as HTMLInputElement).checked"
            >
            Use HTTPS (secure connection)
          </label>
        </div>
      </template>

      <template v-if="type === 'qdrant'">
        <div class="space-y-2">
          <Label for="cred-qdrant-host">QDrant Host</Label>
          <Input
            id="cred-qdrant-host"
            v-model="qdrantHost"
            :placeholder="isEditing ? '(re-enter to update)' : 'localhost'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            QDrant server hostname (e.g., localhost, qdrant.example.com)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-qdrant-port">QDrant Port</Label>
          <Input
            id="cred-qdrant-port"
            v-model="qdrantPort"
            placeholder="6333"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            QDrant HTTP port (default: 6333)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-qdrant-api-key">QDrant API Key</Label>
          <div class="relative">
            <Input
              id="cred-qdrant-api-key"
              v-model="qdrantApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : '(optional)'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Leave empty if QDrant has no authentication
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-qdrant-openai-key">OpenAI API Key</Label>
          <div class="relative">
            <Input
              id="cred-qdrant-openai-key"
              v-model="qdrantOpenaiApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'sk-...'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OpenAI API key for text-embedding-3-large embeddings
          </p>
        </div>
      </template>

      <template v-if="type === 'pgvector'">
        <div class="space-y-2">
          <Label for="cred-pgvector-openai-key">OpenAI API Key</Label>
          <div class="relative">
            <Input
              id="cred-pgvector-openai-key"
              v-model="pgvectorOpenaiApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'sk-...'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OpenAI API key for text-embedding-3-large embeddings. Vectors are stored
            in Heym's own Postgres database — no external service required.
          </p>
        </div>
      </template>

      <template v-if="type === 'model_router'">
        <ModelRouterFields
          :form="modelRouterForm"
          @update:form="modelRouterForm = $event"
        />
      </template>

      <template v-if="type === 'decision'">
        <div class="space-y-2">
          <Label for="cred-decision-base-url">Base URL</Label>
          <Input
            id="cred-decision-base-url"
            v-model="decisionBaseUrl"
            placeholder="https://api.typesafe.ai"
          />
          <p class="text-xs text-muted-foreground">
            The decision model endpoint. Heym appends <code>/v1/systemone</code>. A
            self-hosted endpoint on a private address needs
            <code>HEYM_HTTP_ALLOW_PRIVATE_URLS=true</code>.
          </p>
        </div>
        <div class="space-y-2">
          <Label for="cred-decision-api-key">API Key (optional)</Label>
          <Input
            id="cred-decision-api-key"
            v-model="decisionApiKey"
            type="password"
            placeholder="Leave blank for an endpoint that needs no key"
          />
          <p class="text-xs text-muted-foreground">
            Leave blank when editing to keep the stored key.
          </p>
        </div>

        <div class="space-y-2">
          <div class="flex items-center gap-3">
            <Input
              v-model="decisionTestModel"
              class="w-44"
              placeholder="jev-latest"
            />
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="decision-test-connection-button"
              :loading="decisionTesting"
              :disabled="saving || decisionTesting || !decisionBaseUrl.trim()"
              @click="testDecisionConnection"
            >
              Test Connection
            </Button>
          </div>
          <p
            v-if="decisionTestMessage"
            class="text-xs"
            :class="decisionTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ decisionTestMessage }}
          </p>
          <p class="text-xs text-muted-foreground">
            Sends one tiny question to confirm the endpoint and key work. The model name
            is only used for this test; each Decision node picks its own.
          </p>
        </div>
      </template>

      <template v-if="type === 'rag'">
        <div class="space-y-2">
          <Label for="cred-rag-base-url">Embedding Base URL</Label>
          <Input
            id="cred-rag-base-url"
            v-model="ragEmbeddingBaseUrl"
            placeholder="http://localhost:11434/v1"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Any OpenAI-compatible embeddings endpoint, including the /v1 path
            (Ollama, vLLM, TEI, LM Studio, Together, or api.openai.com/v1).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rag-api-key">API Key (optional)</Label>
          <div class="relative">
            <Input
              id="cred-rag-api-key"
              v-model="ragEmbeddingApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Leave empty for open endpoints'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Local servers usually need no key. Leave blank to keep the stored one.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rag-model">Embedding Model</Label>
          <Input
            id="cred-rag-model"
            v-model="ragEmbeddingModel"
            placeholder="text-embedding-3-large"
            :disabled="saving"
          />
        </div>

        <div class="space-y-2">
          <Label for="cred-rag-dimensions">Dimensions</Label>
          <Input
            id="cred-rag-dimensions"
            v-model="ragEmbeddingDimensions"
            type="number"
            placeholder="1536"
            :disabled="saving || ragDbType === 'pgvector'"
          />
          <p class="text-xs text-muted-foreground">
            {{
              ragDbType === "pgvector"
                ? "Fixed at 1536 by the Postgres (pgvector) column. Switch to Qdrant for any other width."
                : "Vector width the model returns. Use Test Connection to confirm it."
            }}
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rag-db-type">Vector Store</Label>
          <Select
            id="cred-rag-db-type"
            :model-value="ragDbType"
            :options="ragDbTypeOptions"
            :disabled="saving"
            @update:model-value="ragDbType = $event as VectorStoreBackend"
          />
          <p
            v-if="ragDbType === 'pgvector'"
            class="text-xs text-muted-foreground"
          >
            Postgres (pgvector) stores vectors in a fixed vector(1536) column, so
            the embedding model must return 1536 dimensions. Choose Qdrant for any
            other width.
          </p>
          <label
            v-if="ragDbType === 'pgvector'"
            class="flex items-start gap-2 text-sm text-muted-foreground"
          >
            <input
              type="checkbox"
              class="mt-1 rounded border-input"
              :checked="ragRequestDimensions"
              :disabled="saving"
              @change="ragRequestDimensions = ($event.target as HTMLInputElement).checked"
            >
            <span>
              Ask the endpoint to return 1536 dimensions
              <span class="block text-xs">
                For models that can shorten their output (OpenAI text-embedding-3,
                nomic-embed-text-v1.5, jina-v3 and similar). Sends the
                <code>dimensions</code> parameter, which some endpoints reject —
                use Test Connection to confirm before saving.
              </span>
            </span>
          </label>
          <p
            v-else
            class="text-xs text-muted-foreground"
          >
            Qdrant sizes each collection to this credential's dimensions, so any
            width works.
          </p>
        </div>

        <template v-if="ragDbType === 'qdrant'">
          <div class="space-y-2">
            <Label for="cred-rag-qdrant-host">QDrant Host</Label>
            <Input
              id="cred-rag-qdrant-host"
              v-model="ragQdrantHost"
              placeholder="localhost"
              :disabled="saving"
            />
          </div>

          <div class="space-y-2">
            <Label for="cred-rag-qdrant-port">QDrant Port</Label>
            <Input
              id="cred-rag-qdrant-port"
              v-model="ragQdrantPort"
              type="number"
              placeholder="6333"
              :disabled="saving"
            />
          </div>

          <div class="space-y-2">
            <Label for="cred-rag-qdrant-api-key">QDrant API Key (optional)</Label>
            <Input
              id="cred-rag-qdrant-api-key"
              v-model="ragQdrantApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Leave empty for local Qdrant'"
              :disabled="saving"
            />
          </div>
        </template>

        <div class="space-y-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="rag-test-connection-button"
            :loading="ragTesting"
            :disabled="
              saving ||
                ragTesting ||
                !ragEmbeddingBaseUrl.trim() ||
                !ragEmbeddingModel.trim()
            "
            @click="testRagConnection"
          >
            Test Connection
          </Button>
          <p
            v-if="ragTestMessage"
            class="text-xs"
            :class="ragTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ ragTestMessage }}
          </p>
        </div>
      </template>

      <template v-if="type === 'grist'">
        <div class="space-y-2">
          <Label for="cred-grist-server-url">Server URL</Label>
          <Input
            id="cred-grist-server-url"
            v-model="gristServerUrl"
            :placeholder="isEditing ? '(re-enter to update)' : 'https://docs.getgrist.com'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Grist server URL (e.g., https://docs.getgrist.com for hosted, or your self-hosted URL)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-grist-api-key">API Key</Label>
          <div class="relative">
            <Input
              id="cred-grist-api-key"
              v-model="gristApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Enter API key'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Grist API key from your profile settings
          </p>
        </div>
      </template>

      <template v-if="type === 'rabbitmq'">
        <div class="space-y-2">
          <Label for="cred-rabbitmq-host">Host</Label>
          <Input
            id="cred-rabbitmq-host"
            v-model="rabbitmqHost"
            :placeholder="isEditing ? '(re-enter to update)' : 'localhost'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            RabbitMQ server hostname (e.g., localhost, rabbitmq.example.com)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rabbitmq-port">Port</Label>
          <Input
            id="cred-rabbitmq-port"
            v-model="rabbitmqPort"
            placeholder="5672"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            RabbitMQ port (default: 5672)
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rabbitmq-username">Username</Label>
          <Input
            id="cred-rabbitmq-username"
            v-model="rabbitmqUsername"
            :placeholder="isEditing ? '(re-enter to update)' : 'guest'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            RabbitMQ username for authentication
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rabbitmq-password">Password</Label>
          <div class="relative">
            <Input
              id="cred-rabbitmq-password"
              v-model="rabbitmqPassword"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Enter password'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            RabbitMQ password for authentication
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-rabbitmq-vhost">Virtual Host</Label>
          <Input
            id="cred-rabbitmq-vhost"
            v-model="rabbitmqVhost"
            placeholder="/"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            RabbitMQ virtual host (default: /)
          </p>
        </div>
      </template>

      <template v-if="type === 'cohere'">
        <div class="space-y-2">
          <Label for="cred-cohere-api-key">API Key</Label>
          <div class="relative">
            <Input
              id="cred-cohere-api-key"
              v-model="cohereApiKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Enter Cohere API key'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            API key for Cohere or a Cohere-compatible reranker endpoint
          </p>
        </div>
        <div class="space-y-2">
          <Label for="cred-cohere-base-url">Base URL (optional)</Label>
          <Input
            id="cred-cohere-base-url"
            v-model="cohereBaseUrl"
            placeholder="https://rerank.example.com/v1"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Leave empty to use Cohere. Heym sends requests to this URL plus <code>/rerank</code>.
            A private address requires <code>HEYM_HTTP_ALLOW_PRIVATE_URLS</code> to be set on every
            instance, workers included.
          </p>
        </div>
        <div class="space-y-2">
          <Label for="cred-cohere-model">Model (optional)</Label>
          <Input
            id="cred-cohere-model"
            v-model="cohereModel"
            placeholder="rerank-v3.5"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            The model name sent with each request. Leave empty to use rerank-v3.5.
          </p>
        </div>
      </template>

      <template v-if="type === 'flaresolverr'">
        <div class="space-y-2">
          <Label for="cred-flaresolverr-url">FlareSolverr URL</Label>
          <Input
            id="cred-flaresolverr-url"
            v-model="flaresolverrUrl"
            :placeholder="isEditing ? '(re-enter to update)' : 'http://localhost:8191/v1'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            FlareSolverr API endpoint (e.g., http://localhost:8191/v1)
          </p>
        </div>
      </template>

      <BrowserSessionFields
        v-if="type === 'browser_session'"
        v-model:address="browserSession.address"
        v-model:cookies="browserSession.cookies"
        :saved-cookies="props.credential?.public_fields?.cookie_count"
        :editing="isEditing"
        :disabled="saving"
      />
      <BrowserVault
        v-if="open && type === 'browser_session' && credentialsApi.vault"
        ref="browserVault"
        :api="credentialsApi.vault"
        :credential-id="props.credential?.id"
        :address="browserSession.address"
        :disabled="saving"
      />

      <template v-if="type === 'google_sheets'">
        <div class="space-y-2">
          <Label for="cred-gs-client-id">Google Client ID</Label>
          <Input
            id="cred-gs-client-id"
            v-model="gsClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '1234567890-abc.apps.googleusercontent.com'"
            :disabled="saving || gsOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            OAuth2 Client ID from your Google Cloud Console project.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-gs-client-secret">Google Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-gs-client-secret"
              v-model="gsClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'GOCSPX-...'"
              :disabled="saving || gsOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OAuth2 Client Secret from your Google Cloud Console project.
          </p>
        </div>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                Google Account
              </p>
              <p
                v-if="gsOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected — click to authorize
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="gsOAuthConnecting"
              :disabled="saving || gsOAuthConnecting || !gsClientId.trim() || !gsClientSecret.trim() || (gsOAuthConnected && !isEditing)"
              @click="startGoogleSheetsOAuth"
            >
              {{ gsOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="gsOAuth.authUrl.value && !gsOAuthConnected"
            :auth-url="gsOAuth.authUrl.value"
            @open="gsOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="type === 'google_drive'">
        <div class="space-y-2">
          <Label for="cred-gd-client-id">Google Client ID</Label>
          <Input
            id="cred-gd-client-id"
            v-model="gdClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '1234567890-abc.apps.googleusercontent.com'"
            :disabled="saving || gdOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            OAuth2 Client ID from your Google Cloud Console project (Drive scope).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-gd-client-secret">Google Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-gd-client-secret"
              v-model="gdClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'GOCSPX-...'"
              :disabled="saving || gdOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OAuth2 Client Secret from your Google Cloud Console project.
          </p>
        </div>

        <div class="rounded-md border border-amber-500/40 bg-amber-500/5 p-3">
          <p class="text-xs text-amber-600 dark:text-amber-400">
            This credential requests <strong>full Drive access</strong>, because the node works on
            files you already own. Sharing it with a team gives every member the ability to read,
            modify, and delete anything in your Google Drive through a workflow.
          </p>
        </div>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                Google Account
              </p>
              <p
                v-if="gdOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected — click to authorize
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="gdOAuthConnecting"
              :disabled="saving || gdOAuthConnecting || !gdClientId.trim() || !gdClientSecret.trim() || (gdOAuthConnected && !isEditing)"
              @click="startGoogleDriveOAuth"
            >
              {{ gdOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="gdOAuth.authUrl.value && !gdOAuthConnected"
            :auth-url="gdOAuth.authUrl.value"
            @open="gdOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="type === 'google_meet'">
        <div class="space-y-2">
          <Label for="cred-gm-client-id">Google Client ID</Label>
          <Input
            id="cred-gm-client-id"
            v-model="gmClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '1234567890-abc.apps.googleusercontent.com'"
            :disabled="saving || gmOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            OAuth2 Client ID from your Google Cloud Console project (Calendar scope).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-gm-client-secret">Google Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-gm-client-secret"
              v-model="gmClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'GOCSPX-...'"
              :disabled="saving || gmOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OAuth2 Client Secret from your Google Cloud Console project.
          </p>
        </div>

        <p class="text-xs text-muted-foreground">
          Enable the Google Calendar API in your Google Cloud project. Add
          <code>{{ appOrigin }}/api/credentials/google-meet/oauth/callback</code>
          as an authorized redirect URI. This account owns meetings and sends guest invitations.
        </p>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                Google Account
              </p>
              <p
                v-if="gmOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected — click to authorize
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="gmOAuthConnecting"
              :disabled="saving || gmOAuthConnecting || !gmClientId.trim() || !gmClientSecret.trim() || (gmOAuthConnected && !isEditing)"
              @click="startGoogleMeetOAuth"
            >
              {{ gmOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="gmOAuth.authUrl.value && !gmOAuthConnected"
            :auth-url="gmOAuth.authUrl.value"
            @open="gmOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="type === 'gmail'">
        <div class="space-y-2">
          <Label for="cred-gmail-client-id">Google Client ID</Label>
          <Input
            id="cred-gmail-client-id"
            v-model="gmailClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '1234567890-abc.apps.googleusercontent.com'"
            :disabled="saving || gmailOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            OAuth2 Client ID from your Google Cloud Console project (Gmail scope).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-gmail-client-secret">Google Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-gmail-client-secret"
              v-model="gmailClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'GOCSPX-...'"
              :disabled="saving || gmailOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OAuth2 Client Secret from your Google Cloud Console project.
          </p>
        </div>

        <p class="text-xs text-muted-foreground">
          Enable the Gmail API in your Google Cloud project. Add
          <code>{{ appOrigin }}/api/credentials/gmail/oauth/callback</code>
          as an authorized redirect URI. Heym asks to read, send and organize mail (gmail.modify),
          so a Gmail Trigger can mark email as read, archive it or move it to Trash and Gmail Send
          can send from the account. It never deletes mail permanently.
        </p>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                Gmail Account
              </p>
              <p
                v-if="gmailOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected. Click Connect to authorize.
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="gmailOAuthConnecting"
              :disabled="saving || gmailOAuthConnecting || !gmailClientId.trim() || !gmailClientSecret.trim() || (gmailOAuthConnected && !isEditing)"
              @click="startGmailOAuth"
            >
              {{ gmailOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="gmailOAuth.authUrl.value && !gmailOAuthConnected"
            :auth-url="gmailOAuth.authUrl.value"
            @open="gmailOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="isOutlookType(type)">
        <div class="space-y-2">
          <Label>Sign in with</Label>
          <Select
            :model-value="outlookAuthMode"
            :options="OUTLOOK_AUTH_MODE_OPTIONS"
            :disabled="saving || outlookOAuthConnecting"
            @update:model-value="outlookAuthMode = $event === 'ews' ? 'ews' : 'oauth'"
          />
        </div>

        <OutlookExchangeFields
          v-if="outlookAuthMode === 'ews'"
          v-model:email="outlookEwsEmail"
          v-model:username="outlookEwsUsername"
          v-model:password="outlookEwsPassword"
          v-model:server="outlookEwsServer"
          :credential-type="type"
          :credential-id="isEditing ? props.credential?.id : undefined"
          :has-stored-password="outlookHasStoredPassword"
          :disabled="saving"
        />
      </template>

      <template v-if="isOutlookType(type) && outlookAuthMode === 'oauth'">
        <div class="space-y-2">
          <Label for="cred-outlook-client-id">Application (client) ID</Label>
          <Input
            id="cred-outlook-client-id"
            v-model="outlookClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '00000000-0000-0000-0000-000000000000'"
            :disabled="saving || outlookOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            From your app registration in Microsoft Entra ID (App registrations).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-outlook-client-secret">Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-outlook-client-secret"
              v-model="outlookClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Client secret value'"
              :disabled="saving || outlookOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            The secret's Value from Certificates &amp; secrets, not its ID.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-outlook-tenant">Tenant</Label>
          <Input
            id="cred-outlook-tenant"
            v-model="outlookTenant"
            placeholder="common"
            :disabled="saving || outlookOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            <code>common</code> accepts work, school and personal accounts. For one organization's
            mailboxes, enter its tenant ID or domain (for example <code>contoso.com</code>);
            <code>consumers</code> allows only Outlook.com accounts.
          </p>
        </div>

        <p
          v-if="type === 'outlook_calendar'"
          class="text-xs text-muted-foreground"
        >
          Add
          <code>{{ appOrigin }}/api/credentials/outlook-calendar/oauth/callback</code>
          as a Web redirect URI and grant the Microsoft Graph delegated permissions
          <code>Calendars.ReadWrite</code>, <code>User.Read</code> and <code>offline_access</code>.
          The Entra app you use for Outlook Mail works too; add this redirect URI to it. Heym
          reads free time and creates, updates or deletes events with Teams links in your own
          calendars. Some organizations require an administrator to consent first.
        </p>
        <p
          v-else
          class="text-xs text-muted-foreground"
        >
          Add
          <code>{{ appOrigin }}/api/credentials/outlook/oauth/callback</code>
          as a Web redirect URI and grant the Microsoft Graph delegated permissions
          <code>Mail.ReadWrite</code>, <code>Mail.Send</code>, <code>User.Read</code> and
          <code>offline_access</code>. Heym can then mark email as read, move it to Archive or
          Deleted Items, and send email from Outlook Send. It never deletes mail permanently.
          Some organizations require an administrator to consent first.
        </p>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                {{ type === 'outlook_calendar' ? 'Outlook Calendar Account' : 'Outlook Mail Account' }}
              </p>
              <p
                v-if="outlookOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected. Click Connect to authorize.
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="outlookOAuthConnecting"
              :disabled="saving || outlookOAuthConnecting || !outlookClientId.trim() || !outlookClientSecret.trim() || (outlookOAuthConnected && !isEditing)"
              @click="startOutlookOAuth"
            >
              {{ outlookOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="outlookOAuth.authUrl.value && !outlookOAuthConnected"
            :auth-url="outlookOAuth.authUrl.value"
            @open="outlookOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="type === 'bigquery'">
        <div class="space-y-2">
          <Label for="cred-bq-client-id">Google Client ID</Label>
          <Input
            id="cred-bq-client-id"
            v-model="bqClientId"
            :placeholder="isEditing ? '(re-enter to update)' : '1234567890-abc.apps.googleusercontent.com'"
            :disabled="saving || bqOAuthConnecting"
          />
          <p class="text-xs text-muted-foreground">
            OAuth2 Client ID from your Google Cloud Console project (BigQuery scope).
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-bq-client-secret">Google Client Secret</Label>
          <div class="relative">
            <Input
              id="cred-bq-client-secret"
              v-model="bqClientSecret"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'GOCSPX-...'"
              :disabled="saving || bqOAuthConnecting"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            OAuth2 Client Secret from your Google Cloud Console project.
          </p>
        </div>

        <div class="rounded-md border p-3 space-y-2">
          <div class="flex items-center justify-between">
            <div>
              <p class="text-sm font-medium">
                Google Account
              </p>
              <p
                v-if="bqOAuthConnected"
                class="text-xs text-green-600 dark:text-green-400"
              >
                Connected
              </p>
              <p
                v-else
                class="text-xs text-muted-foreground"
              >
                Not connected — click to authorize
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="bqOAuthConnecting"
              :disabled="saving || bqOAuthConnecting || !bqClientId.trim() || !bqClientSecret.trim() || (bqOAuthConnected && !isEditing)"
              @click="startBigQueryOAuth"
            >
              {{ bqOAuthConnected ? (isEditing ? 'Reconnect' : 'Connected') : 'Connect' }}
            </Button>
          </div>
          <OAuthAuthorizeLink
            v-if="bqOAuth.authUrl.value && !bqOAuthConnected"
            :auth-url="bqOAuth.authUrl.value"
            @open="bqOAuth.openAuthPage()"
          />
        </div>
      </template>

      <template v-if="type === 'supabase'">
        <div class="space-y-2">
          <Label for="cred-supabase-url">Project URL</Label>
          <Input
            id="cred-supabase-url"
            v-model="supabaseUrl"
            placeholder="https://your-project.supabase.co"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Supabase project URL. Heym uses the PostgREST API under `/rest/v1`.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-supabase-key">API Key</Label>
          <div class="relative">
            <Input
              id="cred-supabase-key"
              v-model="supabaseKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'service_role or secret key'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p class="text-xs text-muted-foreground">
            Use a key that can read and write the tables your workflows touch.
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-supabase-schema">Default Schema</Label>
          <Input
            id="cred-supabase-schema"
            v-model="supabaseSchema"
            placeholder="public"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Optional. Nodes can override this per workflow step.
          </p>
        </div>

        <div class="flex items-center gap-3">
          <Button
            type="button"
            variant="outline"
            size="sm"
            :loading="supabaseTesting"
            :disabled="saving || supabaseTesting || !canTestSupabaseConnection"
            @click="testSupabaseConnection"
          >
            Test Connection
          </Button>
          <p
            v-if="supabaseTestMessage"
            class="text-xs"
            :class="supabaseTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ supabaseTestMessage }}
          </p>
        </div>
      </template>

      <template v-if="type === 'notion'">
        <div class="space-y-2">
          <Label>Authentication</Label>
          <Select
            v-model="notionAuthMode"
            :options="[
              { value: 'token', label: 'Internal Integration Token' },
              { value: 'oauth', label: 'OAuth (Public Integration)' },
            ]"
            :disabled="saving || notionOAuthConnecting"
          />
        </div>

        <div class="space-y-2">
          <Label
            v-if="notionAuthMode === 'token'"
            for="cred-notion-token"
          >
            Internal Integration Token
          </Label>
          <div class="relative">
            <Input
              v-if="notionAuthMode === 'token'"
              id="cred-notion-token"
              v-model="notionToken"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'ntn_...'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              v-if="notionAuthMode === 'token'"
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
          <p
            v-if="notionAuthMode === 'token'"
            class="text-xs text-muted-foreground"
          >
            Create an internal integration in Notion, then share the required pages and data sources with it.
          </p>
        </div>

        <template v-if="notionAuthMode === 'oauth'">
          <div class="space-y-2">
            <Label for="cred-notion-client-id">OAuth Client ID</Label>
            <Input
              id="cred-notion-client-id"
              v-model="notionClientId"
              placeholder="Public integration OAuth client ID"
              :disabled="saving || notionOAuthConnecting"
            />
          </div>
          <div class="space-y-2">
            <Label for="cred-notion-client-secret">OAuth Client Secret</Label>
            <Input
              id="cred-notion-client-secret"
              v-model="notionClientSecret"
              type="password"
              placeholder="Public integration OAuth client secret"
              :disabled="saving || notionOAuthConnecting"
            />
          </div>
          <div class="flex items-center gap-3">
            <Button
              type="button"
              variant="outline"
              size="sm"
              :loading="notionOAuthConnecting"
              :disabled="saving || notionOAuthConnecting || !notionClientId.trim() || !notionClientSecret.trim() || (notionOAuthConnected && !isEditing)"
              @click="startNotionOAuth"
            >
              {{ notionOAuthConnected ? (isEditing ? "Reconnect" : "Connected") : "Connect" }}
            </Button>
            <span
              v-if="notionOAuthStatusLabel"
              class="text-xs"
              :class="
                notionOAuthConnected
                  ? 'text-emerald-600'
                  : 'text-muted-foreground'
              "
            >
              {{ notionOAuthStatusLabel }}
            </span>
          </div>
          <OAuthAuthorizeLink
            v-if="notionOAuth.authUrl.value && !notionOAuthConnected"
            :auth-url="notionOAuth.authUrl.value"
            @open="notionOAuth.openAuthPage()"
          />
          <p class="text-xs text-muted-foreground">
            Register
            <code>/api/credentials/notion/oauth/callback</code>
            in your Notion public integration.
          </p>
        </template>

        <div
          v-if="notionAuthMode === 'token' || notionOAuthConnected"
          class="flex items-center gap-3"
        >
          <Button
            type="button"
            variant="outline"
            size="sm"
            :loading="notionTesting"
            :disabled="saving || notionTesting || (notionAuthMode === 'token' && !notionToken.trim() && !isEditing)"
            @click="testNotionConnection"
          >
            Test Connection
          </Button>
          <p
            v-if="notionTestMessage"
            class="text-xs"
            :class="notionTestSuccess ? 'text-emerald-600' : 'text-destructive'"
          >
            {{ notionTestMessage }}
          </p>
        </div>
      </template>

      <template v-if="type === 's3'">
        <div class="space-y-2">
          <Label for="cred-s3-access-key-id">Access Key ID <span class="text-destructive">*</span></Label>
          <Input
            id="cred-s3-access-key-id"
            v-model="s3AccessKeyId"
            :placeholder="isEditing ? '(re-enter to update)' : 'AKIA...'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            IAM access key ID for an AWS account with the required S3 permissions.
            <span v-if="isEditing"> Leave all S3 fields blank to keep the current config unchanged.</span>
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-s3-secret-access-key">Secret Access Key <span class="text-destructive">*</span></Label>
          <div class="relative">
            <Input
              id="cred-s3-secret-access-key"
              v-model="s3SecretAccessKey"
              :type="showApiKey ? 'text' : 'password'"
              :placeholder="isEditing ? '••••••• (re-enter to update)' : 'Enter secret key'"
              :disabled="saving"
              class="pr-10"
            />
            <button
              type="button"
              class="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
              @click="showApiKey = !showApiKey"
            >
              <EyeOff
                v-if="showApiKey"
                class="w-4 h-4"
              />
              <Eye
                v-else
                class="w-4 h-4"
              />
            </button>
          </div>
        </div>

        <div class="space-y-2">
          <Label for="cred-s3-region">Region <span class="text-destructive">*</span></Label>
          <Select
            id="cred-s3-region"
            v-model="s3Region"
            :options="AWS_REGION_OPTIONS"
            placeholder="Select AWS region..."
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            AWS region where the bucket lives (for example `us-east-1`).
            <span v-if="isEditing"> Re-enter access key, secret key, and region together to replace the stored config.</span>
          </p>
        </div>

        <div class="space-y-2">
          <Label for="cred-s3-session-token">Session Token</Label>
          <Input
            id="cred-s3-session-token"
            v-model="s3SessionToken"
            :placeholder="isEditing ? '(optional: re-enter to update)' : '(optional)'"
            :disabled="saving"
          />
          <p class="text-xs text-muted-foreground">
            Optional. Use when authenticating with temporary AWS STS credentials.
          </p>
        </div>
      </template>

      <!-- More fields of the app that shows this form, such as who else may use it. -->
      <slot name="fields" />

      <p
        v-if="error"
        role="alert"
        class="text-sm text-destructive"
      >
        {{ error }}
      </p>

      <div class="flex justify-end gap-3 pt-4">
        <Button
          variant="outline"
          type="button"
          :disabled="saving"
          @click="emit('close')"
        >
          Cancel
        </Button>
        <Button
          type="submit"
          :loading="saving"
          :disabled="!isValid"
        >
          {{ isEditing ? 'Save Changes' : ((type === 'google_sheets' && gsOAuthConnected) || (type === 'google_drive' && gdOAuthConnected) || (type === 'google_meet' && gmOAuthConnected) || (type === 'gmail' && gmailOAuthConnected) || (isOutlookType(type) && outlookOAuthConnected) || (type === 'bigquery' && bqOAuthConnected) ? 'Done' : 'Create') }}
        </Button>
      </div>
    </form>
  </Dialog>
</template>
