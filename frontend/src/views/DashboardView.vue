<script setup lang="ts">
import { computed, onMounted, onUnmounted, provide, ref, watch } from "vue";
import { storeToRefs } from "pinia";
import JSZip from "jszip";
import axios from "axios";
import { useRoute, useRouter } from "vue-router";
import { useMediaQuery } from "@vueuse/core";
import {
  AlertTriangle,
  Check,
  Download,
  Edit2,
  FileJson,
  FolderPlus,
  History,
  LayoutTemplate,
  Loader2,
  Palette,
  Pin,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Workflow,
  X,
} from "lucide-vue-next";

import type { DashboardShowcaseTab } from "@/features/showcase/showcase.types";
import type { NodeTemplate, WorkflowTemplate } from "@/features/templates/types/template.types";
import type { CredentialListItem } from "@/types/credential";
import type {
  FolderTree,
  NodeData,
  WorkflowEdge,
  WorkflowListItem,
  WorkflowNode,
  WorkflowRowStatus,
} from "@/types/workflow";
import type { WorkflowStatusFilterValue } from "@/components/Workflows/WorkflowStatusFilter.vue";
import AnalyticsDashboard from "@/components/Analytics/AnalyticsDashboard.vue";
import BoardPanel from "@/components/Board/BoardPanel.vue";
import DashboardChatComposer from "@/components/Chat/DashboardChatComposer.vue";
import CredentialsPanel from "@/components/Credentials/CredentialsPanel.vue";
import DashboardsPanel from "@/components/Dashboards/DashboardsPanel.vue";
import { openHitlHistoryKey } from "@/components/Dashboards/hitlHistory";
import DataTablePanel from "@/components/DataTable/DataTablePanel.vue";
import DrivePanel from "@/components/Drive/DrivePanel.vue";
import WorkflowActionSheet from "@/components/Dialogs/WorkflowActionSheet.vue";
import WorkflowCommandPalette from "@/components/Dialogs/WorkflowCommandPalette.vue";
import DockerLogsViewer from "@/components/LogsTab/DockerLogsViewer.vue";
import FolderTreeItem from "@/components/Folders/FolderTreeItem.vue";
import FolderIconPickerDialog from "@/components/Folders/FolderIconPickerDialog.vue";
import AlertsTab from "@/components/Alerts/AlertsTab.vue";
import WorkflowFolderDropPlaceholder from "@/components/Folders/WorkflowFolderDropPlaceholder.vue";
import GlobalVariablesPanel from "@/components/GlobalVariables/GlobalVariablesPanel.vue";

import AppHeader from "@/components/Layout/AppHeader.vue";
import DashboardNav from "@/components/Layout/DashboardNav.vue";
import QuickWorkflowRunPanel from "@/components/Layout/QuickWorkflowRunPanel.vue";
import WorkspaceShell from "@/components/Layout/WorkspaceShell.vue";
import MCPPanel from "@/components/MCP/MCPPanel.vue";
import ExecutionHistoryAllDialog from "@/components/Panels/ExecutionHistoryAllDialog.vue";
import TeamsPanel from "@/components/Teams/TeamsPanel.vue";
import TracesPanel from "@/components/Traces/TracesPanel.vue";
import Button from "@/components/ui/Button.vue";
import Dialog from "@/components/ui/Dialog.vue";
import Input from "@/components/ui/Input.vue";
import Label from "@/components/ui/Label.vue";
import Textarea from "@/components/ui/Textarea.vue";
import VectorStoresPanel from "@/components/VectorStores/VectorStoresPanel.vue";
import WorkflowListRow from "@/components/Workflows/WorkflowListRow.vue";
import WorkflowOwnerFilter from "@/components/Workflows/WorkflowOwnerFilter.vue";
import WorkflowPreviewPanel from "@/components/Workflows/WorkflowPreviewPanel.vue";
import WorkflowStatusFilter from "@/components/Workflows/WorkflowStatusFilter.vue";
import { useDialogStackLayer } from "@/composables/useDialogStack";
import { useLongPress } from "@/composables/useLongPress";
import { useWorkflowPreview } from "@/composables/useWorkflowPreview";
import { useWorkflowRowStatus } from "@/composables/useWorkflowRowStatus";
import { bindWorkflowDragEdgeScroll } from "@/composables/useWorkflowDragEdgeScroll";
import { onDismissOverlays, pushOverlayState } from "@/composables/useOverlayBackHandler";
import { useRecentWorkflows } from "@/composables/useRecentWorkflows";
import { getDocPath } from "@/docs/manifest";
import ReleaseTourHost from "@/features/release-tour/components/ReleaseTourHost.vue";
import { resolveShowcaseContext } from "@/features/showcase/showcaseResolver";
import TemplatesPage from "@/features/templates/components/TemplatesPage.vue";
import { useRunbookPlayer } from "@/features/runbook/useRunbookPlayer";
import WelcomeTour from "@/features/welcome-tour/components/WelcomeTour.vue";
import { useWelcomeTour } from "@/features/welcome-tour/useWelcomeTour";
import { joinOriginAndPath } from "@/lib/appUrl";
import { dashboardTabAlias } from "@/lib/dashboardTabAliases";
import {
  buildHeymUsersFolder,
  collectHeymUsersWorkflowIds,
  isHeymUsersFolderId,
} from "@/lib/heymUsersFolder";
import { previewRunStartsImmediately, shouldRunInsidePreviewSheet } from "@/lib/previewRun";
import { isPaletteOpenInNewTab } from "@/lib/paletteNavigate";
import { cn } from "@/lib/utils";
import { normalizeWorkflowEdges } from "@/lib/workflowEdges";
import { credentialsApi, folderApi, templatesApi, workflowApi } from "@/services/api";
import { useAuthStore } from "@/stores/auth";
import { useFolderStore } from "@/stores/folder";
import { useQuickDrawerStore } from "@/stores/quickDrawer";
import ScheduledView from "@/views/ScheduledView.vue";

const router = useRouter();
const route = useRoute();
const { startRunbookNewWorkflow } = useRunbookPlayer();
const authStore = useAuthStore();
const folderStore = useFolderStore();
const quickDrawerStore = useQuickDrawerStore();
const { pinnedWorkflowIds: quickDrawerPinnedWorkflowIds } = storeToRefs(quickDrawerStore);
let removeOverlayDismiss: (() => void) | null = null;
const { addRecent } = useRecentWorkflows();
const { isNewcomer, isTourOpen, greetNewcomer, closeTour } = useWelcomeTour();
const paletteAutoOpenId = ref<string | undefined>(undefined);
const paletteAutoOpenKind = ref<"workflow" | "node" | undefined>(undefined);

const routeTabParam = computed(() => route.name === "board-card" ? "board" : route.query.tab);
const tabParam = routeTabParam.value as string;
if (tabParam === "chat") {
  void router.replace("/chats");
}
const initialTabAlias = dashboardTabAlias(tabParam);
if (initialTabAlias) {
  void router.replace({ path: "/", query: { ...route.query, tab: initialTabAlias } });
}

function parseTabParam(raw: string | undefined | null): { tab: string; subPath: string | null } {
  if (!raw) return { tab: "workflows", subPath: null };
  if (raw.startsWith("datatable/")) {
    return { tab: "datatable", subPath: raw.slice("datatable/".length) };
  }
  return { tab: dashboardTabAlias(raw) ?? raw, subPath: null };
}

const validTabs = new Set([
  "workflows", "board", "schedules", "credentials", "globalvariables", "vectorstores", "mcp",
  "traces", "alerts", "analytics", "dashboard", "templates", "teams", "logs", "drive", "datatable",
]);

const parsedInitial = parseTabParam(tabParam === "chat" ? undefined : tabParam);
type TabKey = "workflows" | "board" | "schedules" | "credentials" | "globalvariables" | "vectorstores" | "mcp" | "traces" | "alerts" | "analytics" | "dashboard" | "templates" | "teams" | "logs" | "drive" | "datatable";
const initialTab: TabKey = validTabs.has(parsedInitial.tab) ? (parsedInitial.tab as TabKey) : "workflows";
const dataTableInitialId = ref<string | null>(parsedInitial.tab === "datatable" ? parsedInitial.subPath : null);
const activeTab = ref<TabKey>(initialTab);

const CHAT_COMPOSER_DISMISSED_KEY = "heym-dashboard-chat-composer-dismissed";

function readChatComposerDismissed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(CHAT_COMPOSER_DISMISSED_KEY) === "1";
  } catch {
    return false;
  }
}

const chatComposerDismissed = ref(readChatComposerDismissed());

function dismissChatComposer(): void {
  chatComposerDismissed.value = true;
  try {
    window.localStorage.setItem(CHAT_COMPOSER_DISMISSED_KEY, "1");
  } catch {
    // Ignore storage failures; the composer still hides for this session.
  }
}

function restoreChatComposer(): void {
  chatComposerDismissed.value = false;
  try {
    window.localStorage.removeItem(CHAT_COMPOSER_DISMISSED_KEY);
  } catch {
    // Ignore storage failures; the composer still shows for this session.
  }
}

function openCredentialsTab(): void {
  activeTab.value = "credentials";
}

/** What a link may name on a tab besides the tab itself, such as the dashboard to open. */
const TAB_LINK_PARAMS: Partial<Record<TabKey, string[]>> = {
  traces: ["traceId"],
  dashboard: ["dashboard", "record", "label"],
  credentials: ["credential"],
};

watch(activeTab, (newTab) => {
  const routeTab = Array.isArray(routeTabParam.value) ? routeTabParam.value[0] : routeTabParam.value;
  const isDataTableSubRoute =
    newTab === "datatable" && typeof routeTab === "string" && routeTab.startsWith("datatable/");
  if (!isDataTableSubRoute && (newTab !== "board" || routeTab !== "board")) {
    const query: Record<string, string> = newTab === "workflows" ? {} : { tab: newTab };
    for (const param of TAB_LINK_PARAMS[newTab] ?? []) {
      const value = route.query[param];
      if (typeof value === "string") query[param] = value;
    }
    router.replace({ path: "/", query });
  }

  if (newTab === "workflows") {
    quickDrawerStore.syncPreferencesFromStorage();
    // Other tabs can create workflows without going through this view - the Alerts
    // wizard makes a notify workflow, for one - so the list is refetched on return
    // instead of staying at whatever it was when the dashboard mounted.
    void openHome();
  }
});

watch(
  routeTabParam,
  (newTabParam) => {
    if (newTabParam === "chat") {
      void router.replace("/chats");
      return;
    }
    const aliasTab = dashboardTabAlias(newTabParam as string);
    if (aliasTab) {
      void router.replace({ query: { ...route.query, tab: aliasTab } });
      return;
    }
    const parsed = parseTabParam(newTabParam as string);
    const newTab = validTabs.has(parsed.tab) ? parsed.tab : "workflows";
    if (parsed.tab === "datatable") {
      dataTableInitialId.value = parsed.subPath ?? null;
    }
    if (activeTab.value !== newTab) {
      activeTab.value = newTab as typeof activeTab.value;
    }
  },
);

function onDataTableNavigate(id: string | null): void {
  dataTableInitialId.value = null;
  if (id) {
    router.push({ query: { tab: `datatable/${id}` } });
    return;
  }
  router.replace({ query: { tab: "datatable" } });
}

const workflows = ref<WorkflowListItem[]>([]);
const selectedWorkflowId = ref<string | null>(null);
const statusFilter = ref<WorkflowStatusFilterValue>("all");
const onlyMine = ref(false);
const isPreviewSheetOpen = ref(false);
/** Below the desktop split, Run stays in the sheet: inputs when the workflow has them, otherwise the live result. */
const previewSheetShowsRun = ref(false);
const previewRunLoading = ref(false);
const previewRunError = ref<string | null>(null);
let previewRunRequest = 0;
const workflowSearchQuery = ref("");
const workflowSearchInput = ref<HTMLInputElement | null>(null);
const loading = ref(true);
const showCreateDialog = ref(false);
const newWorkflowName = ref("");
const newWorkflowDescription = ref("");
const creating = ref(false);
const showEditDialog = ref(false);
const editingWorkflow = ref<WorkflowListItem | null>(null);
const editWorkflowName = ref("");
const editWorkflowDescription = ref("");
const editing = ref(false);
const historyOpen = ref(false);
const historyWorkflowId = ref<string | undefined>(undefined);
const historyInitialStatus = ref<string | undefined>(undefined);
const historyExecutionId = ref<string | undefined>(undefined);
const copyingId = ref<string | null>(null);
const toastMessage = ref("");
const toastVisible = ref(false);
const toastType = ref<"error" | "success">("error");

function closeExecutionHistory(): void {
  historyOpen.value = false;
  historyWorkflowId.value = undefined;
  historyInitialStatus.value = undefined;
  historyExecutionId.value = undefined;
}

function openExecutionHistory(workflowId?: string, status?: string): void {
  historyWorkflowId.value = workflowId;
  historyInitialStatus.value = status;
  historyExecutionId.value = undefined;
  historyOpen.value = true;
  pushOverlayState();
}

provide(openHitlHistoryKey, (workflowId: string, executionId: string): void => {
  historyWorkflowId.value = workflowId;
  historyExecutionId.value = executionId;
  historyInitialStatus.value = undefined;
  historyOpen.value = true;
  pushOverlayState();
});

const showFolderDialog = ref(false);
const newFolderName = ref("");
const newFolderDescription = ref("");
const creatingFolder = ref(false);
const parentFolderIdForNew = ref<string | null>(null);

const showRenameFolderDialog = ref(false);
const renamingFolder = ref<FolderTree | null>(null);
const renameFolderName = ref("");
const renameFolderDescription = ref("");
const savingFolderRename = ref(false);

const showFolderIconDialog = ref(false);
const iconPickerFolder = ref<FolderTree | null>(null);
const savingFolderIcon = ref(false);

const draggedWorkflowId = ref<string | null>(null);
const dragOverFolderId = ref<string | null>(null);
const dragOverRoot = ref(false);
const workflowDragEdgeScroll = bindWorkflowDragEdgeScroll();
let workflowDragGhost: HTMLElement | null = null;

const contextMenuFolder = ref<FolderTree | null>(null);
const contextMenuPosition = ref({ x: 0, y: 0 });
const showContextMenu = ref(false);

const isDraggingJsonFile = ref(false);
const dragOverTrash = ref(false);

const draggedWorkflow = computed<WorkflowListItem | null>(() => {
  if (!draggedWorkflowId.value) return null;
  return workflows.value.find((workflow) => workflow.id === draggedWorkflowId.value) ?? null;
});

const canDropDraggedWorkflowToRoot = computed<boolean>(() => {
  return Boolean(draggedWorkflow.value?.folder_id || draggedWorkflow.value?.scheduled_for_deletion);
});

const showCommandPalette = ref(false);

const isMobile = useMediaQuery("(max-width: 767px)");
/** Below this width the preview becomes a bottom sheet instead of a second column. */
const isDesktopSplitView = useMediaQuery("(min-width: 1280px)");
/** The sheet shares the dialog stack, so history opened from it paints above it. */
const previewSheetZIndex = useDialogStackLayer(
  () => isPreviewSheetOpen.value && !isDesktopSplitView.value,
);
const showWorkflowActionSheet = ref(false);
const workflowActionWorkflow = ref<WorkflowListItem | null>(null);
const actionSheetConsumedId = ref<string | null>(null);
const showcaseContext = computed(() => {
  return resolveShowcaseContext({
    routePath: route.path,
    dashboardTab: activeTab.value as DashboardShowcaseTab,
  });
});

// Every dashboard tab, but nowhere else in the app.
const releaseTourEligible = computed(() => {
  return !showCommandPalette.value && !historyOpen.value && !showWorkflowActionSheet.value;
});

/** On the home page the welcome tour comes first, so a newcomer meets one introduction at a time. */
const otherIntrosAllowed = computed(() => activeTab.value !== "workflows" || isNewcomer.value === false);

const longPressTargetWorkflow = ref<WorkflowListItem | null>(null);
const { handlers: longPressHandlers } = useLongPress(() => {
  const w = longPressTargetWorkflow.value;
  if (w) {
    actionSheetConsumedId.value = w.id;
    workflowActionWorkflow.value = w;
    showWorkflowActionSheet.value = true;
    pushOverlayState();
  }
});

const recentTemplates = ref<WorkflowTemplate[]>([]);

async function loadRecentTemplates(): Promise<void> {
  try {
    const all = await templatesApi.list({ type: "workflow" });
    recentTemplates.value = all.workflow_templates.slice(0, 4);
  } catch {
    recentTemplates.value = [];
  }
}

function closeWorkflowActionSheet(): void {
  showWorkflowActionSheet.value = false;
  workflowActionWorkflow.value = null;
  actionSheetConsumedId.value = null;
  longPressTargetWorkflow.value = null;
}

function onWorkflowCardTouchStart(e: TouchEvent, workflow: WorkflowListItem): void {
  longPressTargetWorkflow.value = workflow;
  longPressHandlers.onTouchStart(e);
}

function onWorkflowCardTouchEnd(): void {
  longPressHandlers.onTouchEnd();
  longPressTargetWorkflow.value = null;
}

function onWorkflowCardTouchMove(): void {
  longPressHandlers.onTouchMove();
}

const heymUsersFolder = computed(() =>
  buildHeymUsersFolder(
    workflows.value,
    authStore.user?.email,
    new Set(quickDrawerPinnedWorkflowIds.value),
  ),
);

const otherUsersWorkflowIds = computed(() => collectHeymUsersWorkflowIds(heymUsersFolder.value));

const rootWorkflows = computed(() => {
  const pinnedIds = new Set(quickDrawerPinnedWorkflowIds.value);
  return workflows.value.filter(
    (workflow) =>
      !workflow.folder_id &&
      !workflow.scheduled_for_deletion &&
      !pinnedIds.has(workflow.id) &&
      !otherUsersWorkflowIds.value.has(workflow.id),
  );
});

const pinnedDrawerWorkflows = computed(() => {
  if (quickDrawerPinnedWorkflowIds.value.length === 0) {
    return [];
  }

  const workflowMap = new Map(
    workflows.value
      .filter((workflow) => !workflow.scheduled_for_deletion)
      .map((workflow) => [workflow.id, workflow] as const),
  );

  return quickDrawerPinnedWorkflowIds.value
    .map((workflowId) => workflowMap.get(workflowId) ?? null)
    .filter((workflow): workflow is WorkflowListItem => workflow !== null);
});

const scheduledWorkflows = computed(() => {
  return workflows.value.filter((w) => w.scheduled_for_deletion);
});

const normalizedWorkflowSearchQuery = computed((): string => workflowSearchQuery.value.trim().toLowerCase());
const isWorkflowSearchActive = computed((): boolean => normalizedWorkflowSearchQuery.value.length > 0);

function matchesWorkflowSearch(workflow: WorkflowListItem, normalizedQuery: string): boolean {
  if (normalizedQuery.length === 0) {
    return true;
  }

  return `${workflow.name} ${workflow.description ?? ""} ${workflow.owner_email ?? ""}`.toLowerCase().includes(normalizedQuery);
}

function matchesFolderSearch(folder: FolderTree, normalizedQuery: string): boolean {
  if (normalizedQuery.length === 0) {
    return false;
  }

  return `${folder.name} ${folder.description ?? ""}`.toLowerCase().includes(normalizedQuery);
}

/** Folder contents carry no `is_owner`, so ownership is always read from the workflow list. */
const ownWorkflowIds = computed<Set<string>>(() => {
  return new Set(
    workflows.value.filter((workflow) => workflow.is_owner !== false).map((workflow) => workflow.id),
  );
});

const hasOthersWorkflows = computed((): boolean => ownWorkflowIds.value.size < workflows.value.length);

function matchesOwnerFilter(workflowId: string): boolean {
  return !onlyMine.value || ownWorkflowIds.value.has(workflowId);
}

/**
 * Prunes folders with no visible workflow so a filter never leaves empty shells behind.
 * A folder whose own name matches the search stays with everything inside it; only the status and owner filters still apply.
 * Without a search or status, "Only mine" keeps the folders that were empty to begin with.
 */
function filterFolderTree(folders: FolderTree[], insideMatchedFolder = false): FolderTree[] {
  return folders.flatMap((folder): FolderTree[] => {
    const showAllContents =
      insideMatchedFolder || matchesFolderSearch(folder, normalizedWorkflowSearchQuery.value);
    const children = filterFolderTree(folder.children, showAllContents);
    const folderWorkflows = folder.workflows.filter((workflow) =>
      showAllContents
        ? matchesStatusFilter(workflow) && matchesOwnerFilter(workflow.id)
        : isWorkflowVisible(workflow),
    );
    const nothingHidden =
      children.length === folder.children.length &&
      folderWorkflows.length === folder.workflows.length;
    const keepWhenEmpty =
      nothingHidden &&
      statusFilter.value === "all" &&
      (showAllContents || !isWorkflowSearchActive.value);

    if (children.length === 0 && folderWorkflows.length === 0 && !keepWhenEmpty) {
      return [];
    }

    return [{
      ...folder,
      children,
      workflows: folderWorkflows,
    }];
  });
}

function collectWorkflowIdsInMatchedFolders(
  folders: FolderTree[],
  insideMatchedFolder: boolean,
  workflowIds: Set<string>,
): void {
  for (const folder of folders) {
    const showAllContents =
      insideMatchedFolder || matchesFolderSearch(folder, normalizedWorkflowSearchQuery.value);
    if (showAllContents) {
      for (const workflow of folder.workflows) {
        workflowIds.add(workflow.id);
      }
    }
    collectWorkflowIdsInMatchedFolders(folder.children, showAllContents, workflowIds);
  }
}

function collectFolderIds(folders: FolderTree[], folderIds: Set<string>): void {
  for (const folder of folders) {
    folderIds.add(folder.id);
    collectFolderIds(folder.children, folderIds);
  }
}

const { statusFor, runningWorkflowIds, refresh: refreshRunningWorkflows } = useWorkflowRowStatus();


function matchesStatusFilter(workflow: WorkflowListItem): boolean {
  if (statusFilter.value === "all") return true;
  return statusFor(workflow) === statusFilter.value;
}

function isWorkflowVisible(workflow: WorkflowListItem): boolean {
  return (
    matchesWorkflowSearch(workflow, normalizedWorkflowSearchQuery.value) &&
    matchesStatusFilter(workflow) &&
    matchesOwnerFilter(workflow.id)
  );
}

const workflowStatusCounts = computed<Partial<Record<WorkflowStatusFilterValue, number>>>(() => {
  const countedWorkflows = workflows.value.filter((workflow) => matchesOwnerFilter(workflow.id));
  const counts: Partial<Record<WorkflowStatusFilterValue, number>> = {
    all: countedWorkflows.length,
  };
  for (const workflow of countedWorkflows) {
    const status: WorkflowRowStatus = statusFor(workflow);
    counts[status] = (counts[status] ?? 0) + 1;
  }
  return counts;
});

const displayedRootWorkflows = computed<WorkflowListItem[]>(() => {
  return rootWorkflows.value.filter(isWorkflowVisible);
});

const displayedPinnedDrawerWorkflows = computed<WorkflowListItem[]>(() => {
  return pinnedDrawerWorkflows.value.filter(isWorkflowVisible);
});

const displayedScheduledWorkflows = computed<WorkflowListItem[]>(() => {
  return scheduledWorkflows.value.filter(isWorkflowVisible);
});

const selectedWorkflow = computed<WorkflowListItem | null>(() => {
  if (!selectedWorkflowId.value) return null;
  return workflows.value.find((workflow) => workflow.id === selectedWorkflowId.value) ?? null;
});

const {
  detail: selectedWorkflowDetail,
  lastRun: selectedWorkflowLastRun,
  loading: previewLoading,
  error: previewError,
  reload: reloadWorkflowPreview,
} = useWorkflowPreview(selectedWorkflowId);

async function refreshAdminWorkflow(): Promise<void> {
  await Promise.all([loadWorkflows(), reloadWorkflowPreview()]);
}

const isSelectedWorkflowRunning = computed((): boolean => {
  return selectedWorkflowId.value !== null && runningWorkflowIds.value.has(selectedWorkflowId.value);
});

function selectWorkflow(workflow: WorkflowListItem): void {
  if (selectedWorkflowId.value !== workflow.id) {
    previewSheetShowsRun.value = false;
    previewRunError.value = null;
  }
  selectedWorkflowId.value = workflow.id;
  if (!isDesktopSplitView.value) {
    isPreviewSheetOpen.value = true;
    pushOverlayState();
  }
}

function closePreviewSheet(): void {
  previewRunRequest += 1;
  isPreviewSheetOpen.value = false;
  previewSheetShowsRun.value = false;
  previewRunLoading.value = false;
  previewRunError.value = null;
}

function backToPreviewFromRun(): void {
  previewRunRequest += 1;
  previewSheetShowsRun.value = false;
  previewRunLoading.value = false;
  previewRunError.value = null;
}

function openWorkflowFromRun(event: MouseEvent): void {
  const workflowId = selectedWorkflowId.value;
  if (!workflowId) return;
  openWorkflowFromPreview(workflowId, event);
}

/**
 * On the desktop split, Run opens the right-hand quick drawer. While the preview
 * is a bottom sheet, that handoff only closes the sheet, so the same inputs-and-result
 * flow stays inside it.
 */
async function runWorkflowInQuickDrawer(workflowId: string): Promise<void> {
  if (!shouldRunInsidePreviewSheet(!isDesktopSplitView.value)) {
    closePreviewSheet();
    quickDrawerStore.openDrawer();
    await quickDrawerStore.ensureWorkflows();
    quickDrawerStore.selectWorkflow(workflowId, true);
    return;
  }

  const requestId = previewRunRequest + 1;
  previewRunRequest = requestId;
  previewSheetShowsRun.value = true;
  previewRunLoading.value = true;
  previewRunError.value = null;

  try {
    await quickDrawerStore.ensureWorkflows();
    if (requestId !== previewRunRequest || !isPreviewSheetOpen.value) return;

    quickDrawerStore.selectWorkflow(workflowId, true);
    const inputFieldCount = quickDrawerStore.selectedWorkflow?.inputFields.length;
    if (inputFieldCount === undefined) {
      previewRunError.value = "Could not load this workflow.";
      return;
    }
    if (previewRunStartsImmediately(inputFieldCount)) {
      await quickDrawerStore.runSelectedWorkflow();
    }
  } catch {
    if (requestId === previewRunRequest) {
      previewRunError.value = "Could not start this workflow.";
    }
  } finally {
    if (requestId === previewRunRequest) {
      previewRunLoading.value = false;
    }
  }
}

function openWorkflowFromPreview(id: string, event: MouseEvent): void {
  closePreviewSheet();
  openWorkflow(id, event);
}

/** Opens the workflow with that node selected, so the editor lands on its properties panel. */
function openSelectedWorkflowFromStep(nodeId: string): void {
  const workflowId = selectedWorkflowId.value;
  if (!workflowId) return;
  closePreviewSheet();
  addRecent(workflowId, selectedWorkflow.value?.name ?? "Workflow");
  void router.push({ name: "editor", params: { id: workflowId }, query: { node: nodeId } });
}

/** True when search or a filter leaves the whole listing empty. */
const hasNoVisibleWorkflows = computed((): boolean => {
  if (workflows.value.length === 0) return false;
  return !workflows.value.some(isWorkflowVisible) && displayedFolderTree.value.length === 0;
});

/** Search or a status other than "all" - both prune the tree and force matches open. */
const isWorkflowFilterActive = computed((): boolean => {
  return isWorkflowSearchActive.value || statusFilter.value !== "all";
});

const displayedFolderTree = computed<FolderTree[]>(() => {
  const isPruned = isWorkflowFilterActive.value || onlyMine.value;
  const real = isPruned ? filterFolderTree(folderStore.folderTree) : folderStore.folderTree;
  const virtual = heymUsersFolder.value;
  if (!virtual) return real;
  const virtualTree = isPruned ? filterFolderTree([virtual]) : [virtual];
  return [...real, ...virtualTree];
});

const workflowSearchExpandedFolderIds = computed<Set<string>>(() => {
  const folderIds = new Set<string>();
  if (isWorkflowFilterActive.value) {
    collectFolderIds(displayedFolderTree.value, folderIds);
  }
  return folderIds;
});

const workflowSearchMatchCount = computed((): number => {
  if (!isWorkflowSearchActive.value) {
    return workflows.value.filter((workflow) => matchesOwnerFilter(workflow.id)).length;
  }

  const matchedIds = new Set<string>(
    workflows.value
      .filter((workflow) => matchesWorkflowSearch(workflow, normalizedWorkflowSearchQuery.value))
      .map((workflow) => workflow.id),
  );
  const virtualFolder = heymUsersFolder.value;
  collectWorkflowIdsInMatchedFolders(
    virtualFolder ? [...folderStore.folderTree, virtualFolder] : folderStore.folderTree,
    false,
    matchedIds,
  );
  return [...matchedIds].filter(matchesOwnerFilter).length;
});

const workflowCountLabel = computed((): string => {
  if (!isWorkflowSearchActive.value && !onlyMine.value) {
    return String(workflows.value.length);
  }

  return `${workflowSearchMatchCount.value}/${workflows.value.length}`;
});

const isMac = computed((): boolean => {
  if (typeof navigator === "undefined") {
    return false;
  }

  return navigator.platform.toLowerCase().startsWith("mac") || navigator.userAgent.includes("Mac");
});

const searchShortcutLabel = computed((): string => {
  if (isMobile.value) return "";
  return isMac.value ? "⌘F" : "Ctrl+F";
});

const searchPlaceholder = computed((): string => {
  const label = searchShortcutLabel.value;
  return label ? `Search workflows (${label})` : "Search workflows";
});

function isFolderExpandedForDisplay(folderId: string): boolean {
  return workflowSearchExpandedFolderIds.value.has(folderId) || folderStore.isFolderExpanded(folderId);
}

function clearWorkflowSearch(): void {
  workflowSearchQuery.value = "";
  workflowSearchInput.value?.blur();
}

function clearWorkflowSearchAndKeepFocus(): void {
  workflowSearchQuery.value = "";
  workflowSearchInput.value?.focus();
}

function focusWorkflowSearch(): void {
  if (activeTab.value !== "workflows") {
    activeTab.value = "workflows";
  }

  requestAnimationFrame(() => {
    workflowSearchInput.value?.focus();
    workflowSearchInput.value?.select();
  });
}

function showToast(message: string, type: "error" | "success" = "error"): void {
  toastMessage.value = message;
  toastType.value = type;
  toastVisible.value = true;
  setTimeout(() => {
    toastVisible.value = false;
  }, 4000);
}

function closeContextMenu(): void {
  showContextMenu.value = false;
  contextMenuFolder.value = null;
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!target) return false;
  const element = target as HTMLElement;
  return (
    element.tagName === "INPUT" ||
    element.tagName === "TEXTAREA" ||
    element.isContentEditable ||
    element.closest("input, textarea, [contenteditable]") !== null
  );
}

function handleKeyDown(event: KeyboardEvent): void {
  const isTyping = isTypingTarget(event.target);
  const isMeta = event.metaKey || event.ctrlKey;
  const key = event.key.toLowerCase();

  if (
    key === "escape" &&
    activeTab.value === "workflows" &&
    isWorkflowSearchActive.value &&
    (!isTyping || event.target === workflowSearchInput.value)
  ) {
    event.preventDefault();
    clearWorkflowSearch();
    return;
  }

  if (
    isMeta &&
    key === "f" &&
    activeTab.value === "workflows" &&
    (!isTyping || event.target === workflowSearchInput.value)
  ) {
    event.preventDefault();
    focusWorkflowSearch();
    return;
  }

  if (isMeta && key === "k" && !isTyping) {
    event.preventDefault();
    showCommandPalette.value = true;
    pushOverlayState();
  }
}

function onQuickDrawerPreferencesStorage(): void {
  quickDrawerStore.syncPreferencesFromStorage();
}

function openWorkflowFromPalette(workflowId: string, event?: MouseEvent | KeyboardEvent): void {
  showCommandPalette.value = false;
  const workflow = workflows.value.find((w) => w.id === workflowId);
  if (workflow) {
    addRecent(workflowId, workflow.name);
  }
  if (isPaletteOpenInNewTab(event)) {
    const route = router.resolve({ name: "editor", params: { id: workflowId } });
    window.open(route.href, "_blank");
  } else {
    router.push({ name: "editor", params: { id: workflowId } });
  }
}

async function handleRunbookFromPalette(): Promise<void> {
  showCommandPalette.value = false;
  await startRunbookNewWorkflow();
}

function handleTabSelectFromPalette(tabId: string, event?: MouseEvent | KeyboardEvent): void {
  showCommandPalette.value = false;
  const openInNewTab = isPaletteOpenInNewTab(event);
  if (tabId === "evals") {
    if (openInNewTab) {
      window.open(joinOriginAndPath(window.location.origin, "/evals"), "_blank", "noopener,noreferrer");
    } else {
      router.push("/evals");
    }
  } else if (tabId === "chat") {
    if (openInNewTab) {
      window.open(joinOriginAndPath(window.location.origin, "/chats"), "_blank", "noopener,noreferrer");
    } else {
      router.push("/chats");
    }
  } else {
    if (openInNewTab) {
      const path = tabId === "workflows" ? "/" : `/?tab=${tabId}`;
      window.open(joinOriginAndPath(window.location.origin, path), "_blank", "noopener,noreferrer");
    } else {
      activeTab.value = tabId as typeof activeTab.value;
    }
  }
}

function onDocSelectFromPalette(categoryId: string, slug: string, event?: MouseEvent | KeyboardEvent): void {
  showCommandPalette.value = false;
  const path = getDocPath(categoryId, slug);
  if (isPaletteOpenInNewTab(event)) {
    window.open(joinOriginAndPath(window.location.origin, path), "_blank", "noopener,noreferrer");
  } else {
    router.push(path);
  }
}

function onTemplateSelectFromPalette(templateId: string): void {
  showCommandPalette.value = false;
  paletteAutoOpenId.value = templateId;
  paletteAutoOpenKind.value = "workflow";
  activeTab.value = "templates" as typeof activeTab.value;
}

function onNodeTemplateSelectFromPalette(template: NodeTemplate): void {
  showCommandPalette.value = false;
  paletteAutoOpenId.value = template.id;
  paletteAutoOpenKind.value = "node";
  activeTab.value = "templates" as typeof activeTab.value;
}

onMounted(async () => {
  // Listeners first, so that Ctrl+K works while the page is still filling.
  window.addEventListener("keydown", handleKeyDown);
  document.addEventListener("click", closeContextMenu);
  window.addEventListener("storage", onQuickDrawerPreferencesStorage);
  removeOverlayDismiss = onDismissOverlays(() => {
    showCreateDialog.value = false;
    showEditDialog.value = false;
    closeExecutionHistory();
    showFolderDialog.value = false;
    showRenameFolderDialog.value = false;
    showContextMenu.value = false;
    contextMenuFolder.value = null;
    showCommandPalette.value = false;
    showWorkflowActionSheet.value = false;
    workflowActionWorkflow.value = null;
    actionSheetConsumedId.value = null;
    closePreviewSheet();
    clearWorkflowSearch();
  });
  await authStore.fetchUser();
  quickDrawerStore.hydratePreferences();
  await Promise.all([openHome(), folderStore.fetchFolderTree()]);
  if (workflows.value.length === 0 && folderStore.folderTree.length === 0) {
    await loadRecentTemplates();
  }
});

onUnmounted(() => {
  document.removeEventListener("click", closeContextMenu);
  window.removeEventListener("keydown", handleKeyDown);
  window.removeEventListener("storage", onQuickDrawerPreferencesStorage);
  removeOverlayDismiss?.();
  removeOverlayDismiss = null;
  workflowDragEdgeScroll.stop();
  removeWorkflowDragGhost();
});

async function loadWorkflows(): Promise<void> {
  loading.value = true;
  try {
    workflows.value = await workflowApi.list();
    syncSelectionWithWorkflows();
    void refreshRunningWorkflows();
  } finally {
    loading.value = false;
  }
}

async function openHome(): Promise<void> {
  await loadWorkflows();
  if (activeTab.value === "workflows") greetNewcomer(workflows.value);
}

/**
 * Keeps the preview pointed at something real: drops a selection whose workflow is gone and,
 * on the split-view layout, falls back to the first visible row so the panel is never empty
 * for no reason.
 */
function syncSelectionWithWorkflows(): void {
  if (
    selectedWorkflowId.value &&
    !workflows.value.some((workflow) => workflow.id === selectedWorkflowId.value)
  ) {
    selectedWorkflowId.value = null;
    closePreviewSheet();
  }

  if (selectedWorkflowId.value || !isDesktopSplitView.value) return;

  const firstVisible = workflows.value.find(isWorkflowVisible);
  if (firstVisible) selectedWorkflowId.value = firstVisible.id;
}

async function createWorkflow(): Promise<void> {
  if (!newWorkflowName.value.trim()) return;

  creating.value = true;
  try {
    const workflow = await workflowApi.create({
      name: newWorkflowName.value,
      description: newWorkflowDescription.value || undefined,
    });
    showCreateDialog.value = false;
    newWorkflowName.value = "";
    newWorkflowDescription.value = "";
    addRecent(workflow.id, workflow.name);
    router.push({ name: "editor", params: { id: workflow.id } });
  } finally {
    creating.value = false;
  }
}

async function deleteWorkflow(id: string, event: Event): Promise<void> {
  event.stopPropagation();
  if (!confirm("Are you sure you want to delete this workflow?")) return;

  try {
    await workflowApi.delete(id);
    workflows.value = workflows.value.filter((w) => w.id !== id);
    syncSelectionWithWorkflows();
    await folderStore.fetchFolderTree();
    showToast("Workflow deleted successfully", "success");
  } catch (error: unknown) {
    if (axios.isAxiosError(error) && typeof error.response?.data?.detail === "string") {
      showToast(error.response.data.detail, "error");
    } else if (error instanceof Error) {
      showToast(error.message);
    }
  }
}

function openWorkflow(id: string, event?: MouseEvent): void {
  if (actionSheetConsumedId.value === id) {
    actionSheetConsumedId.value = null;
    return;
  }
  const workflow = workflows.value.find((w) => w.id === id);
  if (workflow) {
    addRecent(id, workflow.name);
  }
  if (event && (event.ctrlKey || event.metaKey)) {
    const route = router.resolve({ name: "editor", params: { id } });
    window.open(route.href, "_blank");
  } else {
    router.push({ name: "editor", params: { id } });
  }
}

function openEditDialog(workflow: WorkflowListItem, event: Event): void {
  event.stopPropagation();
  editingWorkflow.value = workflow;
  editWorkflowName.value = workflow.name;
  editWorkflowDescription.value = workflow.description || "";
  showEditDialog.value = true;
  pushOverlayState();
}

async function updateWorkflow(): Promise<void> {
  if (!editingWorkflow.value) return;
  if (!editWorkflowName.value.trim()) return;

  editing.value = true;
  try {
    const nextDescription = editWorkflowDescription.value.trim() || null;
    const previousDescription = editingWorkflow.value.description?.trim() || null;
    const payload: { name: string; description?: string | null } = {
      name: editWorkflowName.value.trim(),
    };
    if (nextDescription !== previousDescription) {
      payload.description = nextDescription;
    }
    const updated = await workflowApi.update(editingWorkflow.value.id, payload);
    const index = workflows.value.findIndex((w) => w.id === editingWorkflow.value?.id);
    if (index !== -1) {
      workflows.value[index] = { ...workflows.value[index], name: updated.name, description: updated.description };
    }
    if (editingWorkflow.value.folder_id) {
      await folderStore.fetchFolderTree();
    }
    showEditDialog.value = false;
    editingWorkflow.value = null;
  } finally {
    editing.value = false;
  }
}

async function copyWorkflow(id: string, event: Event, scheduleAfterCopy = false): Promise<void> {
  event.stopPropagation();
  if (copyingId.value) return;

  copyingId.value = id;
  try {
    const sourceWorkflow = await workflowApi.get(id);
    const newWorkflow = await workflowApi.create({
      name: `${sourceWorkflow.name} (Copy)`,
      description: sourceWorkflow.description || undefined,
    });
    await workflowApi.update(newWorkflow.id, {
      nodes: sourceWorkflow.nodes,
      edges: sourceWorkflow.edges,
    });
    if (scheduleAfterCopy) {
      await workflowApi.scheduleForDeletion(newWorkflow.id);
    } else if (sourceWorkflow.folder_id) {
      await folderStore.moveWorkflowToFolder(sourceWorkflow.folder_id, newWorkflow.id);
    }
    await loadWorkflows();
    await folderStore.fetchFolderTree();
    showToast("Workflow copied successfully", "success");
  } finally {
    copyingId.value = null;
  }
}

function openCreateFolderDialog(parentId: string | null = null): void {
  parentFolderIdForNew.value = parentId;
  newFolderName.value = "";
  newFolderDescription.value = "";
  showFolderDialog.value = true;
  pushOverlayState();
  closeContextMenu();
}

async function createFolder(): Promise<void> {
  if (!newFolderName.value.trim()) return;

  creatingFolder.value = true;
  try {
    await folderStore.createFolder(
      newFolderName.value.trim(),
      parentFolderIdForNew.value,
      newFolderDescription.value.trim() || null,
    );
    showFolderDialog.value = false;
    newFolderName.value = "";
    newFolderDescription.value = "";
    parentFolderIdForNew.value = null;
    showToast("Folder created successfully", "success");
  } catch (error) {
    if (error instanceof Error) {
      showToast(error.message);
    }
  } finally {
    creatingFolder.value = false;
  }
}

function openRenameFolderDialog(folder: FolderTree): void {
  renamingFolder.value = folder;
  renameFolderName.value = folder.name;
  renameFolderDescription.value = folder.description ?? "";
  showRenameFolderDialog.value = true;
  pushOverlayState();
  closeContextMenu();
}

async function renameFolder(): Promise<void> {
  if (!renamingFolder.value) return;
  if (!renameFolderName.value.trim()) return;

  savingFolderRename.value = true;
  try {
    await folderStore.renameFolder(
      renamingFolder.value.id,
      renameFolderName.value.trim(),
      renameFolderDescription.value.trim() || null,
    );
    showRenameFolderDialog.value = false;
    renamingFolder.value = null;
    showToast("Folder renamed successfully", "success");
  } catch (error) {
    if (error instanceof Error) {
      showToast(error.message);
    }
  } finally {
    savingFolderRename.value = false;
  }
}

function openFolderIconDialog(folder: FolderTree): void {
  iconPickerFolder.value = folderStore.findFolderById(folder.id) ?? folder;
  showFolderIconDialog.value = true;
  pushOverlayState();
  closeContextMenu();
}

async function saveFolderIcon(icon: string | null): Promise<void> {
  if (!iconPickerFolder.value) return;

  savingFolderIcon.value = true;
  try {
    await folderStore.updateFolderIcon(iconPickerFolder.value.id, icon);
    showFolderIconDialog.value = false;
    iconPickerFolder.value = null;
    showToast("Folder icon updated", "success");
  } catch (error) {
    if (error instanceof Error) {
      showToast(error.message);
    }
  } finally {
    savingFolderIcon.value = false;
  }
}

async function deleteFolder(folder: FolderTree): Promise<void> {
  closeContextMenu();

  const workflowCount = countWorkflowsInFolder(folder);
  const message = workflowCount > 0
    ? `Are you sure you want to delete this folder? This will also delete ${workflowCount} workflow(s) inside.`
    : "Are you sure you want to delete this folder?";

  if (!confirm(message)) return;

  try {
    await folderStore.deleteFolder(folder.id);
    await loadWorkflows();
    showToast("Folder deleted successfully", "success");
  } catch (error) {
    if (error instanceof Error) {
      showToast(error.message);
    }
  }
}

function countWorkflowsInFolder(folder: FolderTree): number {
  let count = folder.workflows.length;
  for (const child of folder.children) {
    count += countWorkflowsInFolder(child);
  }
  return count;
}

function removeWorkflowDragGhost(): void {
  workflowDragGhost?.remove();
  workflowDragGhost = null;
}

function createWorkflowDragGhost(event: DragEvent): void {
  const source = event.currentTarget;
  if (!(source instanceof HTMLElement) || !event.dataTransfer) return;

  removeWorkflowDragGhost();
  const sourceRect = source.getBoundingClientRect();
  const ghost = source.cloneNode(true) as HTMLElement;
  ghost.querySelectorAll<HTMLElement>("[data-testid]").forEach((element) => {
    element.removeAttribute("data-testid");
  });
  ghost.removeAttribute("draggable");
  ghost.dataset.testid = "workflow-drag-ghost";
  ghost.setAttribute("aria-hidden", "true");
  ghost.classList.remove("workflow-card--dragging");
  ghost.classList.add("workflow-drag-ghost");
  ghost.style.width = `${sourceRect.width}px`;
  document.body.appendChild(ghost);
  workflowDragGhost = ghost;
  event.dataTransfer.setDragImage(ghost, Math.min(28, sourceRect.width / 4), 24);
}

function resetWorkflowDragState(): void {
  workflowDragEdgeScroll.stop();
  draggedWorkflowId.value = null;
  dragOverFolderId.value = null;
  dragOverRoot.value = false;
  dragOverTrash.value = false;
  removeWorkflowDragGhost();
}

function onDragStartWorkflow(event: DragEvent, workflowId: string): void {
  event.dataTransfer?.setData("workflowId", workflowId);
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = "move";
  }
  draggedWorkflowId.value = workflowId;
  createWorkflowDragGhost(event);
  workflowDragEdgeScroll.start();
}

function onDragEndWorkflow(): void {
  resetWorkflowDragState();
}

function onDragOverFolder(_event: DragEvent, folderId: string): void {
  dragOverFolderId.value = folderId;
  dragOverRoot.value = false;
  dragOverTrash.value = false;
}

function onDragLeaveFolder(folderId: string): void {
  if (dragOverFolderId.value === folderId) {
    dragOverFolderId.value = null;
  }
}

function onDragEnterDropZone(event: DragEvent): void {
  event.preventDefault();
}

function onDragOverRoot(event: DragEvent): void {
  if (!draggedWorkflowId.value) return;
  event.preventDefault();
  event.stopPropagation();
  dragOverFolderId.value = null;
  dragOverTrash.value = false;
  dragOverRoot.value = canDropDraggedWorkflowToRoot.value;
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = canDropDraggedWorkflowToRoot.value ? "move" : "none";
  }
}

function onDragLeaveRoot(event: DragEvent): void {
  const relatedTarget = event.relatedTarget;
  const zone = event.currentTarget;
  if (relatedTarget instanceof Node && zone instanceof HTMLElement && zone.contains(relatedTarget)) {
    return;
  }
  if (!relatedTarget) return;
  dragOverRoot.value = false;
}

async function onDropToFolder(event: DragEvent, folderId: string): Promise<void> {
  event.preventDefault();
  event.stopPropagation();
  if (isHeymUsersFolderId(folderId)) {
    resetWorkflowDragState();
    return;
  }
  const workflowId = event.dataTransfer?.getData("workflowId") || draggedWorkflowId.value;
  const workflow = workflows.value.find((item) => item.id === workflowId);
  resetWorkflowDragState();

  if (workflowId && workflow?.folder_id !== folderId) {
    try {
      await folderStore.moveWorkflowToFolder(folderId, workflowId);
      await loadWorkflows();
      folderStore.expandFolder(folderId);
      showToast("Workflow moved successfully", "success");
    } catch (error) {
      if (error instanceof Error) {
        showToast(error.message);
      }
    }
  }
}

async function onDropToRoot(event: DragEvent): Promise<void> {
  if (!draggedWorkflowId.value) return;
  event.preventDefault();
  event.stopPropagation();
  const workflowId = event.dataTransfer?.getData("workflowId") || draggedWorkflowId.value;
  const workflow = workflows.value.find((item) => item.id === workflowId);
  resetWorkflowDragState();

  if (workflowId) {
    if (workflow?.scheduled_for_deletion) {
      try {
        const updated = await workflowApi.unscheduleForDeletion(workflowId);
        const index = workflows.value.findIndex((w) => w.id === workflowId);
        if (index !== -1) {
          workflows.value[index] = updated;
        }
        showToast("Workflow restored", "success");
      } catch (error) {
        if (error instanceof Error) {
          showToast(error.message);
        }
      }
    } else if (workflow?.folder_id) {
      try {
        await folderStore.removeWorkflowFromFolder(workflowId);
        await loadWorkflows();
        showToast("Workflow moved to root", "success");
      } catch (error) {
        if (error instanceof Error) {
          showToast(error.message);
        }
      }
    }
  }
}

function openContextMenu(event: MouseEvent, folder: FolderTree): void {
  event.preventDefault();
  event.stopPropagation();
  if (folder.virtual) return;
  contextMenuFolder.value = folderStore.findFolderById(folder.id) ?? folder;

  const menuWidth = 160;
  const menuHeight = 210;
  const padding = 8;

  let x = event.clientX;
  let y = event.clientY;

  if (x + menuWidth > window.innerWidth) {
    x = window.innerWidth - menuWidth - padding;
  }
  if (x < padding) {
    x = padding;
  }

  if (y + menuHeight > window.innerHeight) {
    y = window.innerHeight - menuHeight - padding;
  }
  if (y < padding) {
    y = padding;
  }

  contextMenuPosition.value = { x, y };
  showContextMenu.value = true;
  pushOverlayState();
}

function toggleFolder(folderId: string): void {
  folderStore.toggleFolder(folderId);
}

async function downloadFolderAsZip(folder: FolderTree): Promise<void> {
  try {
    const blob = await folderApi.exportZip(folder.id);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${folder.name}.zip`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  } catch {
    showToast("Failed to download folder");
  }
}

/** The chat composer is its own drop target for attachments, so skip workflow import there. */
function isEventInsideChatComposer(event: DragEvent): boolean {
  const target = event.target as HTMLElement | null;
  return Boolean(target?.closest?.("[data-testid='dashboard-chat-composer']"));
}

function handleJsonDragOver(event: DragEvent): void {
  event.preventDefault();
  if (isEventInsideChatComposer(event)) {
    isDraggingJsonFile.value = false;
    return;
  }
  if (event.dataTransfer) {
    const items = event.dataTransfer.items;
    if (items && items.length > 0 && items[0].kind === "file") {
      isDraggingJsonFile.value = true;
      event.dataTransfer.dropEffect = "copy";
    }
  }
}

function handleJsonDragLeave(event: DragEvent): void {
  const relatedTarget = event.relatedTarget as HTMLElement;
  if (!relatedTarget || !event.currentTarget || !(event.currentTarget as HTMLElement).contains(relatedTarget)) {
    isDraggingJsonFile.value = false;
  }
}

const IMPORT_CREDENTIAL_FIELDS = [
  "credentialId",
  "fallbackCredentialId",
  "guardrailCredentialId",
  "rerankerCredentialId",
] as const;

interface WorkflowImportSanitizeContext {
  availableWorkflowIds: Set<string>;
  ownedCredentialIds: Set<string>;
}

function sanitizeImportedNode(
  node: WorkflowNode,
  context: WorkflowImportSanitizeContext,
): WorkflowNode {
  const nextData = { ...node.data } as NodeData & Record<string, unknown>;

  for (const field of IMPORT_CREDENTIAL_FIELDS) {
    const credentialId = typeof nextData[field] === "string" ? nextData[field].trim() : "";
    if (credentialId !== "" && !context.ownedCredentialIds.has(credentialId)) {
      nextData[field] = "";
      if (field === "credentialId" && typeof nextData.model === "string") {
        nextData.model = "";
      }
      if (field === "fallbackCredentialId" && typeof nextData.fallbackModel === "string") {
        nextData.fallbackModel = "";
      }
      if (field === "guardrailCredentialId" && typeof nextData.guardrailModel === "string") {
        nextData.guardrailModel = "";
      }
    }
  }

  if (Array.isArray(nextData.playwrightSteps)) {
    nextData.playwrightSteps = nextData.playwrightSteps.map((step) => {
      if (
        step &&
        typeof step === "object" &&
        "action" in step &&
        step.action === "aiStep" &&
        typeof step.credentialId === "string" &&
        step.credentialId.trim() !== "" &&
        !context.ownedCredentialIds.has(step.credentialId)
      ) {
        return {
          ...step,
          credentialId: "",
          model: "",
        };
      }
      return step;
    });
  }

  if (node.type === "execute") {
    const executeWorkflowId =
      typeof nextData.executeWorkflowId === "string" ? nextData.executeWorkflowId.trim() : "";
    if (executeWorkflowId !== "" && !context.availableWorkflowIds.has(executeWorkflowId)) {
      nextData.executeWorkflowId = "";
      nextData.targetWorkflowName = "";
      nextData.targetWorkflowInputFields = [];
    }
  }

  if (node.type === "agent") {
    const subWorkflowIds = Array.isArray(nextData.subWorkflowIds)
      ? nextData.subWorkflowIds.filter(
        (id): id is string =>
          typeof id === "string" && context.availableWorkflowIds.has(id),
      )
      : [];
    const subWorkflowNamesRaw =
      nextData.subWorkflowNames && typeof nextData.subWorkflowNames === "object"
        ? nextData.subWorkflowNames as Record<string, unknown>
        : {};
    const subWorkflowNames = Object.fromEntries(
      subWorkflowIds.map((id) => {
        const value = subWorkflowNamesRaw[id];
        return [id, typeof value === "string" ? value : ""];
      }),
    );
    nextData.subWorkflowIds = subWorkflowIds;
    nextData.subWorkflowNames = subWorkflowNames;
  }

  return {
    ...node,
    data: nextData as NodeData,
  };
}

async function importZipFile(file: File): Promise<void> {
  let zip: JSZip;
  try {
    zip = await JSZip.loadAsync(file);
  } catch {
    showToast("Invalid ZIP file");
    return;
  }

  const jsonFiles: { path: string; content: string }[] = [];
  const promises: Promise<void>[] = [];

  zip.forEach((relativePath, entry) => {
    if (!entry.dir && relativePath.endsWith(".json")) {
      promises.push(
        entry.async("string").then((content) => {
          jsonFiles.push({ path: relativePath, content });
        }),
      );
    }
  });

  await Promise.all(promises);

  if (jsonFiles.length === 0) {
    showToast("No workflows found in ZIP");
    return;
  }

  const folderIdMap = new Map<string, string>();

  const allFolderPaths = new Set<string>();
  for (const { path } of jsonFiles) {
    const parts = path.split("/");
    for (let i = 1; i < parts.length; i++) {
      allFolderPaths.add(parts.slice(0, i).join("/"));
    }
  }

  const sortedPaths = Array.from(allFolderPaths).sort(
    (a, b) => a.split("/").length - b.split("/").length,
  );

  for (const folderPath of sortedPaths) {
    const parts = folderPath.split("/");
    const name = parts[parts.length - 1];
    const parentPath = parts.slice(0, -1).join("/");
    const parentId = parentPath ? (folderIdMap.get(parentPath) ?? null) : null;

    try {
      const folder = await folderApi.create({ name, parent_id: parentId });
      folderIdMap.set(folderPath, folder.id);
    } catch {
      showToast(`Failed to create folder: ${name}`);
      return;
    }
  }

  let importedCount = 0;
  let credentials: CredentialListItem[] = [];
  try {
    credentials = await credentialsApi.list();
  } catch {
    credentials = [];
  }

  const sanitizeContext: WorkflowImportSanitizeContext = {
    availableWorkflowIds: new Set(workflows.value.map((w) => w.id)),
    ownedCredentialIds: new Set(
      credentials
        .filter((c) => c.is_shared !== true)
        .map((c) => c.id),
    ),
  };

  for (const { path, content } of jsonFiles) {
    try {
      const parsed = JSON.parse(content) as { nodes?: WorkflowNode[]; edges?: WorkflowEdge[]; name?: string };
      if (!parsed.nodes || !Array.isArray(parsed.nodes)) continue;

      const parts = path.split("/");
      const fileName = parts[parts.length - 1].replace(/\.json$/i, "");
      const folderPath = parts.slice(0, -1).join("/");
      const folderId = folderIdMap.get(folderPath) ?? null;

      const workflowName = parsed.name || fileName || "Imported Workflow";
      const sanitizedNodes = parsed.nodes.map((node) => sanitizeImportedNode(node, sanitizeContext));
      const sanitizedEdges = normalizeWorkflowEdges(parsed.edges, sanitizedNodes);

      const workflow = await workflowApi.create({
        name: workflowName,
        description: `Imported from ${file.name}`,
      });
      await workflowApi.update(workflow.id, {
        nodes: sanitizedNodes,
        edges: sanitizedEdges,
      });

      if (folderId) {
        await folderApi.moveWorkflowToFolder(folderId, workflow.id);
      }

      importedCount++;
    } catch {
      // Continue with remaining workflows
    }
  }

  const total = jsonFiles.length;
  if (importedCount === total) {
    showToast(
      importedCount === 1
        ? "Folder imported successfully (1 workflow)"
        : `Folder imported successfully (${importedCount} workflows)`,
      "success",
    );
  } else {
    showToast(`${importedCount}/${total} workflows imported`);
  }

  await folderStore.fetchFolderTree();
  await loadWorkflows();
}

async function handleJsonDrop(event: DragEvent): Promise<void> {
  event.preventDefault();
  isDraggingJsonFile.value = false;
  if (isEventInsideChatComposer(event)) return;

  const files = event.dataTransfer?.files;
  if (!files || files.length === 0) return;

  const file = files[0];

  if (file.type === "application/zip" || file.type === "application/x-zip-compressed" || file.name.endsWith(".zip")) {
    await importZipFile(file);
    return;
  }

  const isJson = file.type === "application/json" || file.name.endsWith(".json");
  if (!isJson) {
    showToast("Please drop a JSON or ZIP file");
    return;
  }

  const fileName = file.name.replace(/\.json$/i, "");

  try {
    const content = await file.text();
    const parsed = JSON.parse(content) as { nodes?: WorkflowNode[]; edges?: WorkflowEdge[]; name?: string };

    if (!parsed.nodes || !Array.isArray(parsed.nodes)) {
      showToast("Invalid workflow file");
      return;
    }

    let credentials: CredentialListItem[] = [];
    try {
      credentials = await credentialsApi.list();
    } catch {
      credentials = [];
    }

    const sanitizeContext: WorkflowImportSanitizeContext = {
      availableWorkflowIds: new Set(workflows.value.map((workflow) => workflow.id)),
      ownedCredentialIds: new Set(
        credentials
          .filter((credential) => credential.is_shared !== true)
          .map((credential) => credential.id),
      ),
    };
    const sanitizedNodes = parsed.nodes.map((node) => sanitizeImportedNode(node, sanitizeContext));
    const sanitizedEdges = normalizeWorkflowEdges(parsed.edges, sanitizedNodes);

    const workflowName = parsed.name || fileName || "Imported Workflow";
    const workflow = await workflowApi.create({
      name: workflowName,
      description: `Imported from ${file.name}`,
    });

    await workflowApi.update(workflow.id, {
      nodes: sanitizedNodes,
      edges: sanitizedEdges,
    });

    showToast(`Workflow "${workflowName}" imported successfully`, "success");
    router.push({ name: "editor", params: { id: workflow.id } });
  } catch {
    showToast("Failed to import workflow file");
  }
}

function onDragOverTrash(event: DragEvent): void {
  if (!draggedWorkflowId.value) return;
  event.preventDefault();
  event.stopPropagation();
  dragOverFolderId.value = null;
  dragOverRoot.value = false;
  dragOverTrash.value = true;
  if (event.dataTransfer) {
    event.dataTransfer.dropEffect = "move";
  }
}

function onDragLeaveTrash(event: DragEvent): void {
  const relatedTarget = event.relatedTarget;
  const zone = event.currentTarget;
  if (relatedTarget instanceof Node && zone instanceof HTMLElement && zone.contains(relatedTarget)) {
    return;
  }
  if (!relatedTarget) return;
  dragOverTrash.value = false;
}

async function onDropToTrash(event: DragEvent): Promise<void> {
  if (!draggedWorkflowId.value) return;
  event.preventDefault();
  event.stopPropagation();
  const workflowId = event.dataTransfer?.getData("workflowId") || draggedWorkflowId.value;
  resetWorkflowDragState();

  if (workflowId) {
    const workflow = workflows.value.find((w) => w.id === workflowId);
    if (workflow && !workflow.scheduled_for_deletion) {
      try {
        const updated = await workflowApi.scheduleForDeletion(workflowId);
        const index = workflows.value.findIndex((w) => w.id === workflowId);
        if (index !== -1) {
          workflows.value[index] = updated;
        }
        await folderStore.fetchFolderTree();
        showToast("Workflow scheduled for deletion", "success");
      } catch (error) {
        if (error instanceof Error) {
          showToast(error.message);
        }
      }
    }
  }
}

async function onActionSheetMoveToFolder(folderId: string): Promise<void> {
  if (!workflowActionWorkflow.value) return;
  try {
    await folderStore.moveWorkflowToFolder(folderId, workflowActionWorkflow.value.id);
    await loadWorkflows();
    showToast("Workflow moved", "success");
  } catch (e) {
    if (e instanceof Error) showToast(e.message);
  }
}

async function onActionSheetMoveToRoot(): Promise<void> {
  if (!workflowActionWorkflow.value) return;
  try {
    await folderStore.removeWorkflowFromFolder(workflowActionWorkflow.value.id);
    await loadWorkflows();
    showToast("Moved to root", "success");
  } catch (e) {
    if (e instanceof Error) showToast(e.message);
  }
}

async function onActionSheetScheduleDeletion(): Promise<void> {
  if (!workflowActionWorkflow.value) return;
  try {
    await workflowApi.scheduleForDeletion(workflowActionWorkflow.value.id);
    await loadWorkflows();
    await folderStore.fetchFolderTree();
    showToast("Scheduled for deletion", "success");
  } catch (e) {
    if (e instanceof Error) showToast(e.message);
  }
}

async function onActionSheetRestore(): Promise<void> {
  if (!workflowActionWorkflow.value) return;
  try {
    await workflowApi.unscheduleForDeletion(workflowActionWorkflow.value.id);
    await loadWorkflows();
    showToast("Restored", "success");
  } catch (e) {
    if (e instanceof Error) showToast(e.message);
  }
}

function onActionSheetCopy(e: Event): void {
  if (workflowActionWorkflow.value) copyWorkflow(workflowActionWorkflow.value.id, e);
}

function onActionSheetEdit(e: Event): void {
  if (workflowActionWorkflow.value) openEditDialog(workflowActionWorkflow.value, e);
}

function onActionSheetDelete(e: Event): void {
  if (workflowActionWorkflow.value) deleteWorkflow(workflowActionWorkflow.value.id, e);
}

function onActionSheetTogglePin(): void {
  if (workflowActionWorkflow.value) quickDrawerStore.togglePin(workflowActionWorkflow.value.id);
}

async function restoreFromTrash(workflowId: string, event: Event): Promise<void> {
  event.stopPropagation();
  try {
    const updated = await workflowApi.unscheduleForDeletion(workflowId);
    const index = workflows.value.findIndex((w) => w.id === workflowId);
    if (index !== -1) {
      workflows.value[index] = updated;
    }
    showToast("Workflow restored", "success");
  } catch (error) {
    if (error instanceof Error) {
      showToast(error.message);
    }
  }
}

</script>

<template>
  <WorkspaceShell
    :enabled="true"
    :showcase-context="showcaseContext"
    :intro-video-enabled="otherIntrosAllowed"
  >
    <div class="min-h-screen bg-background overflow-x-clip">
      <AppHeader :on-open-command-palette="() => { showCommandPalette = true; pushOverlayState(); }">
        <template #before-docs>
          <div
            id="release-tour-launcher-slot"
            class="contents"
          />
        </template>
        <template #actions>
          <Button
            variant="ghost"
            size="sm"
            class="gap-2 min-h-[44px] min-w-[44px] sm:min-w-auto text-foreground"
            @click="openExecutionHistory()"
          >
            <History class="w-4 h-4" />
            <span class="hidden sm:inline">History</span>
          </Button>
        </template>
      </AppHeader>

      <main class="dashboard-main px-3 sm:px-4 py-4 sm:py-6 md:py-8">
        <div class="absolute top-0 left-0 right-0 h-[500px] pointer-events-none overflow-hidden">
          <div class="absolute inset-0 bg-gradient-to-b from-primary/[0.03] via-transparent to-transparent" />
          <div class="absolute inset-0 bg-dots-pattern opacity-30" />
        </div>
        <div class="w-full max-w-7xl mx-auto relative">
          <DashboardNav />

          <div
            v-if="activeTab === 'workflows'"
            data-testid="workflow-import-dropzone"
            class="relative"
            @dragover="handleJsonDragOver"
            @dragleave="handleJsonDragLeave"
            @drop="handleJsonDrop"
          >
            <Transition
              enter-active-class="transition-opacity duration-200"
              leave-active-class="transition-opacity duration-200"
              enter-from-class="opacity-0"
              leave-to-class="opacity-0"
            >
              <div
                v-if="isDraggingJsonFile"
                class="absolute inset-0 z-50 flex items-center justify-center bg-background/90 backdrop-blur-sm border-2 border-dashed border-primary rounded-2xl pointer-events-none"
              >
                <div class="flex flex-col items-center gap-3 text-primary">
                  <div class="w-20 h-20 rounded-2xl bg-primary/10 flex items-center justify-center">
                    <FileJson class="w-10 h-10" />
                  </div>
                  <span class="text-lg font-medium">Drop JSON or ZIP to import</span>
                </div>
              </div>
            </Transition>

            <DashboardChatComposer
              v-if="!chatComposerDismissed"
              @dismiss="dismissChatComposer"
              @open-credentials="openCredentialsTab"
            />

            <div class="relative z-10 flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
              <div class="sm:flex-1">
                <div class="flex items-center gap-3">
                  <h2 class="text-xl md:text-2xl font-bold tracking-tight">
                    Workflows
                  </h2>
                  <span
                    v-if="!loading && workflows.length > 0"
                    class="inline-flex items-center px-2 py-px rounded-full text-xs font-medium bg-primary/10 text-primary ring-1 ring-inset ring-primary/20 mt-0.5 dark:bg-primary/15 dark:text-accent-foreground dark:ring-primary/35"
                  >
                    {{ workflowCountLabel }}
                  </span>
                  <div class="ml-auto flex items-center gap-1.5 sm:hidden">
                    <Button
                      variant="outline"
                      size="sm"
                      class="min-h-[36px] min-w-[36px]"
                      title="New folder"
                      @click="openCreateFolderDialog(null)"
                    >
                      <FolderPlus class="w-3.5 h-3.5" />
                    </Button>
                    <Button
                      variant="gradient"
                      size="sm"
                      data-testid="new-workflow-button-mobile"
                      @click="showCreateDialog = true; pushOverlayState()"
                    >
                      <Plus class="w-3.5 h-3.5" />
                      New
                    </Button>
                  </div>
                </div>
                <p class="text-muted-foreground mt-0.5 text-sm">
                  Create, orchestrate and run your modular autonomous agents
                  <span class="sm:hidden"> · Long press for move/delete</span>
                </p>
              </div>
              <div class="flex flex-wrap items-center justify-end gap-x-1.5 gap-y-2 sm:gap-y-1.5 lg:min-w-0 lg:flex-nowrap">
                <Button
                  v-if="chatComposerDismissed"
                  variant="ghost"
                  size="sm"
                  class="order-1 mr-auto gap-1.5 sm:order-none sm:mr-0"
                  data-testid="dashboard-chat-composer-restore"
                  @click="restoreChatComposer"
                >
                  <Sparkles class="w-4 h-4" />
                  Ask AI
                </Button>
                <div
                  v-if="!loading && (workflows.length > 0 || folderStore.folderTree.length > 0)"
                  class="relative order-2 min-w-[9rem] flex-1 sm:order-none sm:w-72 sm:min-w-[220px] sm:flex-initial md:w-80"
                >
                  <Search class="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                  <input
                    id="workflow-search"
                    ref="workflowSearchInput"
                    v-model="workflowSearchQuery"
                    type="text"
                    autocomplete="off"
                    class="h-11 min-h-[44px] md:h-9 w-full rounded-xl border border-border bg-background px-9 py-2 text-sm shadow-sm transition-all duration-200 placeholder:text-muted-foreground/60 hover:border-border/80 focus-visible:outline-none focus-visible:border-primary focus-visible:ring-2 focus-visible:ring-primary/15"
                    :placeholder="searchPlaceholder"
                    @keydown.esc.prevent.stop="clearWorkflowSearch"
                  >
                  <button
                    v-if="isWorkflowSearchActive"
                    type="button"
                    title="Clear search"
                    class="absolute right-1.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
                    @click="clearWorkflowSearchAndKeepFocus"
                  >
                    <X class="h-4 w-4" />
                  </button>
                </div>
                <div
                  v-if="!loading && workflows.length > 0"
                  class="order-1 flex items-center gap-1.5 sm:order-none"
                >
                  <WorkflowOwnerFilter
                    v-if="hasOthersWorkflows"
                    v-model="onlyMine"
                  />
                  <WorkflowStatusFilter
                    v-model="statusFilter"
                    :counts="workflowStatusCounts"
                  />
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  class="order-2 hidden sm:order-none sm:inline-flex"
                  @click="openCreateFolderDialog(null)"
                >
                  <FolderPlus class="w-3.5 h-3.5" />
                  New Folder
                </Button>
                <Button
                  variant="gradient"
                  size="sm"
                  class="hidden sm:inline-flex"
                  data-testid="new-workflow-button"
                  @click="showCreateDialog = true; pushOverlayState()"
                >
                  <Plus class="w-3.5 h-3.5" />
                  New Workflow
                </Button>
              </div>
            </div>

            <div
              v-if="loading"
              class="relative z-10 space-y-2"
            >
              <div
                v-for="i in 5"
                :key="i"
                class="flex items-center gap-3 rounded-xl border border-border/50 bg-card px-3 py-3 sm:px-4"
              >
                <div class="h-9 w-9 shrink-0 animate-pulse rounded-lg bg-muted sm:h-10 sm:w-10" />
                <div class="flex-1 space-y-2">
                  <div class="h-4 w-1/3 animate-pulse rounded bg-muted" />
                  <div class="h-3 w-2/3 animate-pulse rounded bg-muted" />
                  <div class="h-3 w-24 animate-pulse rounded bg-muted" />
                </div>
              </div>
            </div>

            <div
              v-else-if="workflows.length === 0 && folderStore.folderTree.length === 0"
              class="relative z-10 flex flex-col items-center justify-center text-center py-24 px-4 gap-4"
            >
              <Workflow class="w-12 h-12 text-primary opacity-50" />
              <p class="text-sm text-muted-foreground max-w-md">
                Create a workflow or start from a template
              </p>

              <!-- Template chips -->
              <div
                v-if="recentTemplates.length > 0"
                class="flex flex-col items-center gap-3 mt-2 w-full max-w-xl"
              >
                <div class="flex items-center gap-2 text-xs text-muted-foreground/70">
                  <LayoutTemplate class="w-3.5 h-3.5" />
                  <span>Quick start templates</span>
                </div>
                <div class="flex flex-wrap justify-center gap-2">
                  <button
                    v-for="t in recentTemplates"
                    :key="t.id"
                    class="px-3 py-1.5 text-xs rounded-full border border-border/50 bg-muted/20 hover:bg-muted/50 hover:border-primary/30 text-muted-foreground hover:text-foreground transition-all"
                    type="button"
                    @click="activeTab = 'templates'"
                  >
                    {{ t.name }}
                  </button>
                  <button
                    class="px-3 py-1.5 text-xs rounded-full border border-border/50 bg-muted/20 hover:bg-muted/50 hover:border-primary/30 text-muted-foreground hover:text-primary transition-all"
                    type="button"
                    @click="activeTab = 'templates'"
                  >
                    Browse all →
                  </button>
                </div>
              </div>

              <!-- Action buttons -->
              <div class="flex flex-col sm:flex-row items-center justify-center gap-2 mt-4">
                <Button
                  variant="gradient"
                  size="sm"
                  class="px-6"
                  @click="showCreateDialog = true; pushOverlayState()"
                >
                  <Plus class="w-4 h-4" />
                  Create Workflow
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  class="px-4"
                  @click="openCreateFolderDialog(null)"
                >
                  <FolderPlus class="w-4 h-4" />
                  New Folder
                </Button>
              </div>
            </div>

            <div
              v-else
              class="relative z-10 flex flex-col gap-4 xl:flex-row xl:items-start"
            >
              <div
                class="min-w-0 flex-1 space-y-1.5"
                data-testid="workflow-master-list"
              >
                <div
                  v-if="hasNoVisibleWorkflows"
                  class="flex flex-col items-center justify-center rounded-xl border border-dashed border-border/70 bg-muted/10 px-4 py-16 text-center"
                >
                  <Search class="mb-3 h-8 w-8 text-muted-foreground/60" />
                  <p class="text-sm font-medium text-foreground">
                    No workflows found
                  </p>
                  <p class="mt-1 max-w-md text-xs text-muted-foreground">
                    {{ statusFilter === 'all'
                      ? 'Try a different title, description or folder name.'
                      : 'Try a different title, description, folder name or status filter.' }}
                  </p>
                  <Button
                    v-if="statusFilter !== 'all'"
                    variant="ghost"
                    size="sm"
                    class="mt-3"
                    @click="statusFilter = 'all'"
                  >
                    Clear status filter
                  </Button>
                  <Button
                    v-if="onlyMine && hasOthersWorkflows"
                    variant="ghost"
                    size="sm"
                    class="mt-3"
                    @click="onlyMine = false"
                  >
                    Show everyone's workflows
                  </Button>
                </div>

                <div
                  v-if="displayedPinnedDrawerWorkflows.length > 0"
                  class="mb-4 space-y-2"
                >
                  <div class="flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-[0.18em] text-muted-foreground">
                    <Pin class="h-3.5 w-3.5 text-primary" />
                    Pinned
                  </div>

                  <WorkflowListRow
                    v-for="(workflow, index) in displayedPinnedDrawerWorkflows"
                    :key="workflow.id"
                    :workflow="workflow"
                    :status="statusFor(workflow)"
                    :selected="selectedWorkflowId === workflow.id"
                    :pinned="true"
                    :index="index"
                    :copying-id="copyingId"
                    :is-dragging="draggedWorkflowId === workflow.id"
                    :is-mobile="isMobile"
                    :on-touch-start-row="onWorkflowCardTouchStart"
                    :on-touch-end-row="onWorkflowCardTouchEnd"
                    :on-touch-move-row="onWorkflowCardTouchMove"
                    @select="selectWorkflow"
                    @open="(id, event) => openWorkflow(id, event)"
                    @edit="openEditDialog"
                    @copy="copyWorkflow"
                    @delete="deleteWorkflow"
                    @toggle-pin="quickDrawerStore.togglePin"
                    @drag-start="onDragStartWorkflow"
                    @drag-end="onDragEndWorkflow"
                  />
                </div>

                <div
                  v-for="folder in displayedFolderTree"
                  :key="folder.id"
                  class="folder-item"
                >
                  <FolderTreeItem
                    :folder="folder"
                    :is-expanded="isFolderExpandedForDisplay(folder.id)"
                    :force-expanded-folder-ids="workflowSearchExpandedFolderIds"
                    :drag-over-folder-id="dragOverFolderId"
                    :dragged-workflow-id="draggedWorkflowId"
                    :dragged-workflow-folder-id="draggedWorkflow?.folder_id ?? null"
                    :dragged-workflow-name="draggedWorkflow?.name ?? 'Workflow'"
                    :copying-id="copyingId"
                    :selected-workflow-id="selectedWorkflowId"
                    :pinned-workflow-ids="quickDrawerPinnedWorkflowIds"
                    :status-for="statusFor"
                    :is-mobile="isMobile"
                    :on-workflow-touch-start="onWorkflowCardTouchStart"
                    :on-workflow-touch-end="onWorkflowCardTouchEnd"
                    :on-workflow-touch-move="onWorkflowCardTouchMove"
                    @toggle="toggleFolder"
                    @expand="folderStore.expandFolder"
                    @drag-over="onDragOverFolder"
                    @drag-leave="onDragLeaveFolder"
                    @drop="onDropToFolder"
                    @context-menu="openContextMenu"
                    @create-subfolder="openCreateFolderDialog"
                    @rename-folder="openRenameFolderDialog"
                    @change-folder-icon="openFolderIconDialog"
                    @download-folder="downloadFolderAsZip"
                    @delete-folder="deleteFolder"
                    @select-workflow="selectWorkflow"
                    @open-workflow="(id, e) => openWorkflow(id, e)"
                    @edit-workflow="openEditDialog"
                    @copy-workflow="copyWorkflow"
                    @delete-workflow="deleteWorkflow"
                    @toggle-pin-workflow="quickDrawerStore.togglePin"
                    @drag-start-workflow="onDragStartWorkflow"
                    @drag-end-workflow="onDragEndWorkflow"
                  />
                </div>

                <div
                  v-if="!isWorkflowFilterActive || displayedRootWorkflows.length > 0 || draggedWorkflowId"
                  data-testid="workflow-root-drop-zone"
                  :data-drop-active="String(dragOverRoot)"
                  :class="cn(
                    'rounded-xl border-2 border-dashed p-1 transition-all',
                    dragOverRoot ? 'border-primary bg-primary/5' : 'border-transparent'
                  )"
                  @dragenter="onDragEnterDropZone"
                  @dragover="onDragOverRoot"
                  @dragleave="onDragLeaveRoot"
                  @drop="onDropToRoot"
                >
                  <div class="space-y-1.5">
                    <WorkflowFolderDropPlaceholder
                      v-if="dragOverRoot && draggedWorkflow"
                      target-id="root"
                      target-kind="Root"
                      target-label="Workflows / Root"
                      :workflow-name="draggedWorkflow.name"
                      :valid="true"
                    />
                    <WorkflowListRow
                      v-for="(workflow, index) in displayedRootWorkflows"
                      :key="workflow.id"
                      :workflow="workflow"
                      :status="statusFor(workflow)"
                      :selected="selectedWorkflowId === workflow.id"
                      :pinned="quickDrawerPinnedWorkflowIds.includes(workflow.id)"
                      :index="index"
                      :copying-id="copyingId"
                      :is-dragging="draggedWorkflowId === workflow.id"
                      :is-mobile="isMobile"
                      :on-touch-start-row="onWorkflowCardTouchStart"
                      :on-touch-end-row="onWorkflowCardTouchEnd"
                      :on-touch-move-row="onWorkflowCardTouchMove"
                      @select="selectWorkflow"
                      @open="(id, event) => openWorkflow(id, event)"
                      @edit="openEditDialog"
                      @copy="copyWorkflow"
                      @delete="deleteWorkflow"
                      @toggle-pin="quickDrawerStore.togglePin"
                      @drag-start="onDragStartWorkflow"
                      @drag-end="onDragEndWorkflow"
                    />
                  </div>
                </div>

                <div
                  v-if="!isWorkflowFilterActive || displayedScheduledWorkflows.length > 0 || draggedWorkflowId"
                  :class="cn(
                    'mt-6 rounded-xl border-2 border-dashed p-3 transition-all duration-300',
                    dragOverTrash ? 'border-destructive bg-destructive/5' : 'border-border/40 bg-muted/5'
                  )"
                  @dragenter="onDragEnterDropZone"
                  @dragover="onDragOverTrash"
                  @dragleave="onDragLeaveTrash"
                  @drop="onDropToTrash"
                >
                  <div
                    class="flex items-center gap-2"
                    :class="{ 'mb-3': displayedScheduledWorkflows.length > 0 || draggedWorkflowId }"
                  >
                    <div class="flex h-8 w-8 items-center justify-center rounded-lg bg-destructive/10 text-destructive">
                      <Trash2 class="h-4 w-4" />
                    </div>
                    <div>
                      <h3 class="text-sm font-semibold text-muted-foreground">
                        Scheduled for Deletion
                      </h3>
                      <p class="hidden text-xs text-muted-foreground/70 sm:block">
                        Drag workflows here - they will be deleted at 23:59 if all start nodes are deactivated
                      </p>
                    </div>
                  </div>

                  <div
                    v-if="draggedWorkflowId && !workflows.find((w) => w.id === draggedWorkflowId)?.scheduled_for_deletion"
                    class="mb-4 mt-4 rounded-xl border border-dashed border-destructive/30 py-4 text-center text-sm text-destructive"
                  >
                    Drop here to schedule for deletion
                  </div>

                  <div
                    v-if="displayedScheduledWorkflows.length > 0"
                    class="space-y-1.5"
                  >
                    <WorkflowListRow
                      v-for="(workflow, index) in displayedScheduledWorkflows"
                      :key="workflow.id"
                      :workflow="workflow"
                      :status="statusFor(workflow)"
                      :selected="selectedWorkflowId === workflow.id"
                      :index="index"
                      :copying-id="copyingId"
                      :is-dragging="draggedWorkflowId === workflow.id"
                      :is-mobile="isMobile"
                      :on-touch-start-row="onWorkflowCardTouchStart"
                      :on-touch-end-row="onWorkflowCardTouchEnd"
                      :on-touch-move-row="onWorkflowCardTouchMove"
                      @select="selectWorkflow"
                      @open="(id, event) => openWorkflow(id, event)"
                      @edit="openEditDialog"
                      @copy="(id, event) => copyWorkflow(id, event, true)"
                      @delete="deleteWorkflow"
                      @restore="restoreFromTrash"
                      @drag-start="onDragStartWorkflow"
                      @drag-end="onDragEndWorkflow"
                    />
                  </div>
                </div>
              </div>

              <aside
                v-if="isDesktopSplitView"
                class="sticky top-[4.5rem] flex max-h-[calc(100vh-5.25rem)] w-full shrink-0 flex-col overflow-hidden rounded-2xl border border-border/60 bg-card/60 shadow-sm backdrop-blur-sm xl:w-[44%] xl:max-w-[640px]"
                data-testid="workflow-preview-aside"
              >
                <WorkflowPreviewPanel
                  :summary="selectedWorkflow"
                  :detail="selectedWorkflowDetail"
                  :last-run="selectedWorkflowLastRun"
                  :loading="previewLoading"
                  :error="previewError"
                  :running="isSelectedWorkflowRunning"
                  @go-to-workflow="openWorkflowFromPreview"
                  @run="runWorkflowInQuickDrawer"
                  @open-history="openExecutionHistory"
                  @open-step="openSelectedWorkflowFromStep"
                  @changed="refreshAdminWorkflow"
                />
              </aside>
            </div>
          </div>

          <CredentialsPanel v-else-if="activeTab === 'credentials'" />

          <GlobalVariablesPanel v-else-if="activeTab === 'globalvariables'" />

          <TemplatesPage
            v-else-if="activeTab === 'templates'"
            :key="paletteAutoOpenId ?? 'templates'"
          />

          <DrivePanel v-else-if="activeTab === 'drive'" />

          <DataTablePanel
            v-else-if="activeTab === 'datatable'"
            :initial-table-id="dataTableInitialId"
            @navigate="onDataTableNavigate"
          />

          <AlertsTab v-else-if="activeTab === 'alerts'" />

          <VectorStoresPanel v-else-if="activeTab === 'vectorstores'" />

          <MCPPanel v-else-if="activeTab === 'mcp'" />

          <ScheduledView v-else-if="activeTab === 'schedules'" />

          <TracesPanel v-else-if="activeTab === 'traces'" />

          <AnalyticsDashboard
            v-else-if="activeTab === 'analytics'"
            @open-error-history="(wfId) => openExecutionHistory(wfId, 'error')"
          />

          <DashboardsPanel v-else-if="activeTab === 'dashboard'" />

          <BoardPanel v-else-if="activeTab === 'board'" />

          <TeamsPanel v-else-if="activeTab === 'teams'" />

          <div
            v-else-if="activeTab === 'logs'"
            class="flex h-[calc(100vh-14rem)] flex-col"
          >
            <DockerLogsViewer />
          </div>
        </div>
      </main>

      <Dialog
        :open="showCreateDialog"
        title="Create New Workflow"
        @close="showCreateDialog = false"
      >
        <form
          class="space-y-4"
          @submit.prevent="createWorkflow"
        >
          <div class="space-y-2">
            <Label for="name">Name</Label>
            <Input
              id="name"
              v-model="newWorkflowName"
              placeholder="My Workflow"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="description">Description (optional)</Label>
            <Textarea
              id="description"
              v-model="newWorkflowDescription"
              placeholder="What does this workflow do?"
              :rows="3"
            />
          </div>
          <div class="flex flex-col-reverse sm:flex-row justify-end gap-3 pt-4">
            <Button
              variant="outline"
              type="button"
              @click="showCreateDialog = false"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="gradient"
              :loading="creating"
              :disabled="!newWorkflowName.trim()"
            >
              Create Workflow
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        :open="showEditDialog"
        title="Workflow Settings"
        @close="showEditDialog = false"
      >
        <form
          class="space-y-4"
          @submit.prevent="updateWorkflow"
        >
          <div class="space-y-2">
            <Label for="edit-name">Name</Label>
            <Input
              id="edit-name"
              v-model="editWorkflowName"
              placeholder="Workflow name"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="edit-description">Description (optional)</Label>
            <Textarea
              id="edit-description"
              v-model="editWorkflowDescription"
              placeholder="What does this workflow do?"
              :rows="3"
            />
          </div>
          <div class="flex flex-col-reverse sm:flex-row justify-end gap-3 pt-4">
            <Button
              variant="outline"
              type="button"
              @click="showEditDialog = false"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              :loading="editing"
              :disabled="!editWorkflowName.trim()"
            >
              Save Changes
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        :open="showFolderDialog"
        title="Create New Folder"
        @close="showFolderDialog = false"
      >
        <form
          class="space-y-4"
          @submit.prevent="createFolder"
        >
          <div class="space-y-2">
            <Label for="folder-name">Folder Name</Label>
            <Input
              id="folder-name"
              v-model="newFolderName"
              placeholder="My Folder"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="folder-description">Description</Label>
            <Textarea
              id="folder-description"
              v-model="newFolderDescription"
              placeholder="What lives in this folder? (optional)"
              :rows="2"
              maxlength="500"
            />
          </div>
          <div class="flex flex-col-reverse sm:flex-row justify-end gap-3 pt-4">
            <Button
              variant="outline"
              type="button"
              @click="showFolderDialog = false"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              :loading="creatingFolder"
              :disabled="!newFolderName.trim()"
            >
              Create
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        :open="showRenameFolderDialog"
        title="Edit Folder"
        @close="showRenameFolderDialog = false"
      >
        <form
          class="space-y-4"
          @submit.prevent="renameFolder"
        >
          <div class="space-y-2">
            <Label for="rename-folder-name">Folder Name</Label>
            <Input
              id="rename-folder-name"
              v-model="renameFolderName"
              placeholder="Folder name"
              required
            />
          </div>
          <div class="space-y-2">
            <Label for="rename-folder-description">Description</Label>
            <Textarea
              id="rename-folder-description"
              v-model="renameFolderDescription"
              placeholder="What lives in this folder? (optional)"
              :rows="2"
              maxlength="500"
            />
          </div>
          <div class="flex flex-col-reverse sm:flex-row justify-end gap-3 pt-4">
            <Button
              variant="outline"
              type="button"
              @click="showRenameFolderDialog = false"
            >
              Cancel
            </Button>
            <Button
              type="submit"
              :loading="savingFolderRename"
              :disabled="!renameFolderName.trim()"
            >
              Save
            </Button>
          </div>
        </form>
      </Dialog>

      <FolderIconPickerDialog
        :open="showFolderIconDialog"
        :folder-name="iconPickerFolder?.name ?? ''"
        :current-icon="iconPickerFolder?.icon ?? null"
        @close="showFolderIconDialog = false; iconPickerFolder = null"
        @save="saveFolderIcon"
      />

      <Teleport to="body">
        <div
          v-if="showContextMenu && contextMenuFolder"
          :style="{ left: contextMenuPosition.x + 'px', top: contextMenuPosition.y + 'px' }"
          class="fixed z-50 min-w-[160px] bg-popover/95 backdrop-blur-xl border border-border/50 rounded-xl shadow-metallic py-1.5"
        >
          <button
            class="w-full px-3 py-2 text-sm text-left flex items-center gap-2 hover:bg-accent/50 rounded-lg mx-1 transition-colors"
            style="width: calc(100% - 8px)"
            @click="openCreateFolderDialog(contextMenuFolder.id)"
          >
            <FolderPlus class="w-4 h-4" />
            New Subfolder
          </button>
          <div class="border-t border-border/50 my-1.5" />
          <button
            class="w-full px-3 py-2 text-sm text-left flex items-center gap-2 hover:bg-accent/50 rounded-lg mx-1 transition-colors"
            style="width: calc(100% - 8px)"
            @click="openRenameFolderDialog(contextMenuFolder)"
          >
            <Edit2 class="w-4 h-4" />
            Rename
          </button>
          <div class="border-t border-border/50 my-1.5" />
          <button
            class="w-full px-3 py-2 text-sm text-left flex items-center gap-2 hover:bg-accent/50 rounded-lg mx-1 transition-colors"
            style="width: calc(100% - 8px)"
            @click="openFolderIconDialog(contextMenuFolder)"
          >
            <Palette class="w-4 h-4" />
            Change icon
          </button>
          <div class="border-t border-border/50 my-1.5" />
          <button
            class="w-full px-3 py-2 text-sm text-left flex items-center gap-2 hover:bg-accent/50 rounded-lg mx-1 transition-colors"
            style="width: calc(100% - 8px)"
            @click="downloadFolderAsZip(contextMenuFolder); showContextMenu = false"
          >
            <Download class="w-4 h-4" />
            Download as ZIP
          </button>
          <div class="border-t border-border/50 my-1.5" />
          <button
            class="w-full px-3 py-2 text-sm text-left flex items-center gap-2 text-destructive hover:bg-destructive/10 rounded-lg mx-1 transition-colors"
            style="width: calc(100% - 8px)"
            @click="deleteFolder(contextMenuFolder)"
          >
            <Trash2 class="w-4 h-4" />
            Delete
          </button>
        </div>
      </Teleport>

      <ExecutionHistoryAllDialog
        :open="historyOpen"
        :workflow-id="historyWorkflowId"
        :initial-execution-id="historyExecutionId"
        :initial-status="historyInitialStatus"
        @close="closeExecutionHistory"
      />

      <WorkflowCommandPalette
        :open="showCommandPalette"
        :workflows="workflows"
        context="dashboard"
        :active-tab="activeTab"
        @select="openWorkflowFromPalette"
        @tab-select="handleTabSelectFromPalette"
        @doc-select="onDocSelectFromPalette"
        @template-select="onTemplateSelectFromPalette"
        @node-template-select="onNodeTemplateSelectFromPalette"
        @runbook="handleRunbookFromPalette"
        @close="showCommandPalette = false"
      />

      <Teleport to="body">
        <Transition
          enter-active-class="transition-opacity duration-200"
          leave-active-class="transition-opacity duration-150"
          enter-from-class="opacity-0"
          leave-to-class="opacity-0"
        >
          <div
            v-if="isPreviewSheetOpen && !isDesktopSplitView"
            class="fixed inset-0 bg-background/70 backdrop-blur-sm"
            :style="{ zIndex: previewSheetZIndex }"
            @click="closePreviewSheet"
          />
        </Transition>
        <Transition
          enter-active-class="transition-transform duration-250 ease-out"
          leave-active-class="transition-transform duration-200 ease-in"
          enter-from-class="translate-y-full"
          leave-to-class="translate-y-full"
        >
          <div
            v-if="isPreviewSheetOpen && !isDesktopSplitView"
            class="fixed inset-x-0 bottom-0 flex max-h-[88vh] flex-col rounded-t-2xl border-t border-border bg-card shadow-2xl"
            :style="{ zIndex: previewSheetZIndex + 1 }"
            role="dialog"
            aria-label="Workflow preview"
            data-testid="workflow-preview-sheet"
          >
            <div class="relative h-4 shrink-0">
              <span
                class="absolute left-1/2 top-1.5 h-1 w-9 -translate-x-1/2 rounded-full bg-border"
                aria-hidden="true"
              />
              <button
                type="button"
                class="absolute right-1.5 top-2.5 flex h-10 w-10 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
                aria-label="Close preview"
                @click="closePreviewSheet"
              >
                <X class="h-5 w-5" />
              </button>
            </div>
            <div class="flex min-h-0 flex-1 flex-col overflow-hidden pb-[env(safe-area-inset-bottom)]">
              <div
                v-if="previewSheetShowsRun && previewRunLoading"
                class="flex flex-1 items-center justify-center gap-2 px-6 text-sm text-muted-foreground"
                data-testid="workflow-preview-run-loading"
              >
                <Loader2 class="h-4 w-4 animate-spin" />
                Preparing run...
              </div>
              <div
                v-else-if="previewSheetShowsRun && previewRunError"
                class="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center"
                data-testid="workflow-preview-run-error"
              >
                <p class="text-sm text-destructive">
                  {{ previewRunError }}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  @click="backToPreviewFromRun"
                >
                  Back
                </Button>
              </div>
              <QuickWorkflowRunPanel
                v-else-if="previewSheetShowsRun"
                :show-close="false"
                :show-pin="false"
                :show-eyebrow="false"
                compact
                back-label="Back to preview"
                @back="backToPreviewFromRun"
                @go-to-workflow="openWorkflowFromRun"
              />
              <WorkflowPreviewPanel
                v-else
                :summary="selectedWorkflow"
                :detail="selectedWorkflowDetail"
                :last-run="selectedWorkflowLastRun"
                :loading="previewLoading"
                :error="previewError"
                :running="isSelectedWorkflowRunning"
                @go-to-workflow="openWorkflowFromPreview"
                @run="runWorkflowInQuickDrawer"
                @open-history="openExecutionHistory"
                @open-step="openSelectedWorkflowFromStep"
                @changed="refreshAdminWorkflow"
              />
            </div>
          </div>
        </Transition>
      </Teleport>

      <WorkflowActionSheet
        :open="showWorkflowActionSheet"
        :workflow="workflowActionWorkflow"
        :folder-tree="folderStore.folderTree"
        :pinned="workflowActionWorkflow ? quickDrawerPinnedWorkflowIds.includes(workflowActionWorkflow.id) : false"
        @close="closeWorkflowActionSheet"
        @move-to-folder="onActionSheetMoveToFolder"
        @move-to-root="onActionSheetMoveToRoot"
        @schedule-deletion="onActionSheetScheduleDeletion"
        @restore="onActionSheetRestore"
        @copy="onActionSheetCopy"
        @edit="onActionSheetEdit"
        @delete="onActionSheetDelete"
        @toggle-pin="onActionSheetTogglePin"
      />

      <Transition
        enter-active-class="transition ease-out duration-300"
        enter-from-class="translate-y-2 opacity-0"
        enter-to-class="translate-y-0 opacity-100"
        leave-active-class="transition ease-in duration-200"
        leave-from-class="translate-y-0 opacity-100"
        leave-to-class="translate-y-2 opacity-0"
      >
        <div
          v-if="toastVisible"
          :class="cn(
            'toast-notification fixed bottom-4 right-4 sm:bottom-6 sm:right-6 z-50 flex items-center gap-3 px-4 py-3 rounded-xl shadow-metallic max-w-sm',
            toastType === 'error' ? 'bg-destructive text-white' : 'bg-emerald-500 text-white'
          )"
        >
          <AlertTriangle
            v-if="toastType === 'error'"
            class="w-5 h-5 shrink-0"
          />
          <Check
            v-else
            class="w-5 h-5 shrink-0"
          />
          <span class="text-sm font-medium">{{ toastMessage }}</span>
          <button
            class="ml-auto p-1.5 hover:bg-white/20 rounded-lg transition-colors"
            @click="toastVisible = false"
          >
            <X class="w-4 h-4" />
          </button>
        </div>
      </Transition>

      <ReleaseTourHost
        :eligible="releaseTourEligible"
        :auto-open="otherIntrosAllowed"
      />
      <WelcomeTour
        :open="isTourOpen"
        @close="closeTour()"
        @create="closeTour(); showCreateDialog = true; pushOverlayState()"
        @browse-templates="closeTour(); activeTab = 'templates'"
      />
    </div>
  </WorkspaceShell>
</template>

<style scoped>
.dashboard-main {
  background: hsl(var(--background));
  min-height: calc(100vh - 4rem);
  position: relative;
}

.tab-container {
  scrollbar-width: none;
  -ms-overflow-style: none;
}

.tab-container::-webkit-scrollbar {
  display: none;
}

.tab-item {
  position: relative;
}

.tab-item::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  opacity: 0;
  background: linear-gradient(135deg,
      hsl(var(--primary) / 0.1) 0%,
      transparent 100%);
  transition: opacity 0.2s ease;
}

.tab-item:hover::before {
  opacity: 1;
}

.empty-state-icon {
  box-shadow:
    0 0 60px hsl(var(--primary) / 0.15),
    0 0 120px hsl(var(--primary) / 0.08);
}

/* ── Workflow row drag affordances ── */

:global(.workflow-card--dragging) {
  border-style: dashed !important;
  opacity: 0.3 !important;
  transform: scale(0.985) !important;
  box-shadow: none !important;
}

:global(.workflow-drag-ghost) {
  position: fixed !important;
  top: -1000px !important;
  left: -1000px !important;
  z-index: 9999 !important;
  max-width: 360px !important;
  border-color: hsl(var(--primary) / 0.7) !important;
  background: hsl(var(--card) / 0.96) !important;
  opacity: 0.94 !important;
  pointer-events: none !important;
  transform: rotate(1.5deg) scale(0.98) !important;
  box-shadow:
    0 18px 42px hsl(0 0% 0% / 0.24),
    0 0 0 3px hsl(var(--primary) / 0.12) !important;
}

:global(.workflow-drag-ghost button) {
  display: none !important;
}

/* ── Toast ── */

.toast-notification {
  box-shadow:
    0 8px 32px hsl(0 0% 0% / 0.25),
    0 0 0 1px hsl(0 0% 100% / 0.05);
  animation: toast-enter 0.35s cubic-bezier(0.22, 1, 0.36, 1);
}

/* ── Animations ── */

@keyframes toast-enter {
  from {
    opacity: 0;
    transform: translateY(8px) scale(0.96);
  }

  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}
</style>
