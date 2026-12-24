<script setup lang="ts">
import { computed, ref, watch, nextTick, onMounted, onUnmounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Activity,
  BarChart3,
  BellRing,
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Database,
  FlaskConical,
  HardDrive,
  Key,
  LayoutDashboard,
  LayoutTemplate,
  MessageCircle,
  Server,
  SquareKanban,
  Table2,
  Terminal,
  Users,
  Variable,
  Workflow,
} from "lucide-vue-next";
import {
  TooltipContent,
  TooltipPortal,
  TooltipProvider,
  TooltipRoot,
  TooltipTrigger,
} from "radix-vue";

import DashboardNavPreview from "@/components/Layout/DashboardNavPreview.vue";
import { onDismissOverlays } from "@/composables/useOverlayBackHandler";
import { cn } from "@/lib/utils";

const router = useRouter();
const route = useRoute();

const tabs = [
  { id: "workflows", label: "Workflows", icon: Workflow, preview: "Build, organize and open your AI workflows." },
  { id: "board", label: "Board", icon: SquareKanban, preview: "Move cards across columns, and each column runs its workflows on them." },
  { id: "schedules", label: "Scheduled", icon: CalendarClock, preview: "See on a calendar when your scheduled workflows run next." },
  { id: "traces", label: "Traces", icon: Activity, preview: "Follow every AI call with its prompt, tools, time and cost." },
  { id: "alerts", label: "Alerts", icon: BellRing, preview: "Get told when errors, run time, AI cost or run counts cross your limit." },
  { id: "mcp", label: "MCP / A2A", icon: Server, preview: "Let Claude, ChatGPT, Cursor and other agents use your workflows as tools." },
  { id: "chat", label: "Chat", icon: MessageCircle, preview: "Ask a question or describe a job, and Heym does it or builds a workflow for it." },
  { id: "analytics", label: "Analytics", icon: BarChart3, preview: "See how often your workflows run, how fast they are and what fails." },
  { id: "datatable", label: "DataTable", icon: Table2, preview: "Keep structured data in tables that your workflows read and write." },
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard, preview: "Turn the results of your workflows into charts on one page." },
  { id: "vectorstores", label: "Vectors", icon: Database, preview: "Add documents here, and your workflows find the answers in them." },
  { id: "globalvariables", label: "Variables", icon: Variable, preview: "Store a value once and use it in all your workflows." },
  { id: "templates", label: "Templates", icon: LayoutTemplate, preview: "Start from a ready workflow or node instead of an empty canvas." },
  { id: "drive", label: "Drive", icon: HardDrive, preview: "Find, download and share the files that your workflows and Chat make." },
  { id: "credentials", label: "Credentials", icon: Key, preview: "Keep the API keys and sign-ins of your workflows in one place." },
  { id: "evals", label: "Evals", icon: FlaskConical, preview: "Test your prompts and agents against the answers you expect." },
  { id: "teams", label: "Teams", icon: Users, preview: "Group people, and share workflows, credentials and data with them." },
  { id: "logs", label: "Logs", icon: Terminal, preview: "Read the container logs of your Heym installation." },
] as const;

type DashboardTabId = (typeof tabs)[number]["id"];

const validQueryTabs = new Set<string>(
  tabs
    .map((tab) => tab.id)
    .filter((id) => id !== "evals" && id !== "chat"),
);

const activeTab = computed<DashboardTabId>(() => {
  if (route.name === "board-card") return "board";
  if (route.path === "/evals") return "evals";
  if (route.path.startsWith("/chats")) return "chat";

  const rawTab = route.query.tab;
  const tabParam = Array.isArray(rawTab) ? rawTab[0] : rawTab;
  if (typeof tabParam === "string") {
    if (validQueryTabs.has(tabParam)) return tabParam as DashboardTabId;
    if (tabParam.startsWith("datatable/")) return "datatable";
  }

  return "workflows";
});

function getTabHref(tabId: (typeof tabs)[number]["id"]): string {
  if (tabId === "evals") return "/evals";
  if (tabId === "chat") return "/chats";
  if (tabId === "workflows") return "/";
  return `/?tab=${tabId}`;
}

function goToTab(tabId: (typeof tabs)[number]["id"], event?: MouseEvent): void {
  const openInNewTab = event && (event.ctrlKey || event.metaKey);
  const href = getTabHref(tabId);

  if (openInNewTab) {
    const fullUrl = new URL(href, window.location.origin).href;
    window.open(fullUrl, "_blank", "noopener,noreferrer");
    return;
  }

  if (tabId === "evals") {
    router.push("/evals");
    return;
  }
  if (tabId === "chat") {
    router.push("/chats");
    return;
  }
  if (tabId === "workflows") {
    router.push("/");
    return;
  }
  router.push({ path: "/", query: { tab: tabId } });
}

/** The tab whose card is open. */
const previewTab = ref<DashboardTabId | null>(null);

function setPreview(tabId: DashboardTabId, open: boolean): void {
  if (open) previewTab.value = tabId;
  else if (previewTab.value === tabId) previewTab.value = null;
}

// The app's Escape handler stops the key before it reaches the card.
let stopDismissListener: (() => void) | null = null;

const tabContainerRef = ref<HTMLElement | null>(null);
const showLeftShadow = ref(false);
const showRightShadow = ref(false);

function updateShadows(): void {
  const container = tabContainerRef.value;
  if (!container) return;
  showLeftShadow.value = container.scrollLeft > 2;
  showRightShadow.value = container.scrollLeft + container.clientWidth < container.scrollWidth - 2;
}

let resizeObserver: ResizeObserver | null = null;

function isTabFullyVisible(container: HTMLElement, tabEl: HTMLElement): boolean {
  const containerRect = container.getBoundingClientRect();
  const tabRect = tabEl.getBoundingClientRect();
  const padding = 4;
  return (
    tabRect.left >= containerRect.left + padding &&
    tabRect.right <= containerRect.right - padding
  );
}

const TAB_ANIM_KEY = "dashboardNav:tabScrollAnimPlayed";

onMounted(() => {
  stopDismissListener = onDismissOverlays(() => {
    previewTab.value = null;
  });
  nextTick(() => {
    const container = tabContainerRef.value;
    if (!container) return;

    updateShadows();

    resizeObserver = new ResizeObserver(() => updateShadows());
    resizeObserver.observe(container);

    if (container.scrollWidth <= container.clientWidth + 4) return;

    if (sessionStorage.getItem(TAB_ANIM_KEY)) return;
    sessionStorage.setItem(TAB_ANIM_KEY, "1");

    const originalScrollLeft = container.scrollLeft;
    const maxScrollLeft = container.scrollWidth - container.clientWidth;
    const targetScrollLeft = maxScrollLeft > 0 ? maxScrollLeft : originalScrollLeft + 60;

    container.scrollTo({ left: targetScrollLeft, behavior: "smooth" });

    window.setTimeout(() => {
      if (!tabContainerRef.value) return;
      tabContainerRef.value.scrollTo({ left: originalScrollLeft, behavior: "smooth" });
    }, 450);
  });
});

onUnmounted(() => {
  stopDismissListener?.();
  resizeObserver?.disconnect();
});

watch(activeTab, () => {
  nextTick(() => {
    const container = tabContainerRef.value;
    if (!container) return;
    const activeEl = container.querySelector<HTMLElement>(
      `[data-tab-id="${activeTab.value}"]`,
    );
    if (!activeEl) return;
    if (isTabFullyVisible(container, activeEl)) return;
    activeEl.scrollIntoView({ block: "nearest", inline: "center", behavior: "auto" });
  });
}, { immediate: true });
</script>

<template>
  <div class="relative mb-5 w-full shrink-0">
    <Transition name="tab-fade">
      <div
        v-if="showLeftShadow"
        data-testid="dashboard-tabs-fade-left"
        class="pointer-events-none absolute left-0 top-0 bottom-0 z-10 flex w-16 items-center justify-start rounded-l-2xl pl-2"
        style="background: linear-gradient(to right, hsl(var(--card)) 0%, hsl(var(--card) / 0.9) 35%, transparent 100%)"
      >
        <ChevronLeft
          class="h-5 w-5 text-muted-foreground"
          aria-hidden="true"
        />
      </div>
    </Transition>
    <Transition name="tab-fade">
      <div
        v-if="showRightShadow"
        data-testid="dashboard-tabs-fade-right"
        class="pointer-events-none absolute right-0 top-0 bottom-0 z-10 flex w-16 items-center justify-end rounded-r-2xl pr-2"
        style="background: linear-gradient(to left, hsl(var(--card)) 0%, hsl(var(--card) / 0.9) 35%, transparent 100%)"
      >
        <ChevronRight
          class="h-5 w-5 text-muted-foreground motion-safe:animate-pulse"
          aria-hidden="true"
        />
      </div>
    </Transition>

    <div
      ref="tabContainerRef"
      :class="cn(
        'tab-container flex items-center gap-5 p-2 sm:p-2.5 rounded-2xl bg-card/60 border border-border/50 overflow-x-auto backdrop-blur-md shadow-sm scrollbar-thin w-full',
      )"
      @scroll="updateShadows"
    >
      <TooltipProvider
        :delay-duration="350"
        disable-hoverable-content
        ignore-non-keyboard-focus
      >
        <!-- The open tab gets no card: its page is already on screen. -->
        <TooltipRoot
          v-for="tab in tabs"
          :key="tab.id"
          :open="previewTab === tab.id"
          :disabled="activeTab === tab.id"
          @update:open="setPreview(tab.id, $event)"
        >
          <TooltipTrigger as-child>
            <button
              :data-tab-id="tab.id"
              :aria-label="tab.label"
              :class="cn(
                'tab-item flex shrink-0 items-center justify-center gap-1.5 px-2 sm:px-2.5 py-1.5 min-h-[36px] rounded-lg text-sm font-medium transition-all duration-250 whitespace-nowrap',
                activeTab === tab.id
                  ? 'bg-primary text-primary-foreground shadow-md'
                  : 'text-muted-foreground hover:text-foreground hover:bg-muted/60'
              )"
              @click="goToTab(tab.id, $event)"
            >
              <component
                :is="tab.icon"
                class="tab-icon w-4 h-4"
              />
              <span class="hidden sm:inline">{{ tab.label }}</span>
            </button>
          </TooltipTrigger>
          <TooltipPortal>
            <TooltipContent
              side="bottom"
              :side-offset="18"
              :collision-padding="12"
              :aria-label="tab.preview"
              class="pointer-events-none z-[200] w-96 max-w-[calc(100vw-1.5rem)] animate-[fade-in_0.15s_ease-out] overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl data-[state=closed]:animate-[fade-out_0.1s_ease-in_forwards]"
            >
              <DashboardNavPreview
                :tab="tab.id"
                :text="tab.preview"
              />
            </TooltipContent>
          </TooltipPortal>
        </TooltipRoot>
      </TooltipProvider>
    </div>
  </div>
</template>

<style scoped>
.tab-fade-enter-active,
.tab-fade-leave-active {
  transition: opacity 0.15s ease;
}
.tab-fade-enter-from,
.tab-fade-leave-to {
  opacity: 0;
}

/* --- icon hover animation keyframes --- */
@keyframes icon-spin {
  0%   { transform: rotate(0deg); }
  100% { transform: rotate(360deg); }
}

@keyframes icon-tick {
  0%, 100% { transform: rotate(0deg); }
  25%       { transform: rotate(-15deg); }
  75%       { transform: rotate(10deg); }
}

@keyframes icon-pop {
  0%, 100% { transform: scale(1); }
  50%       { transform: scale(1.25); }
}

@keyframes icon-bounce {
  0%, 100% { transform: translateY(0); }
  40%       { transform: translateY(-4px); }
  70%       { transform: translateY(-2px); }
}

@keyframes icon-pulse {
  0%, 100% { transform: scale(1); }
  40%       { transform: scale(1.2); }
  70%       { transform: scale(0.95); }
}

@keyframes icon-slide {
  0%, 100% { transform: translateX(0); }
  40%       { transform: translateX(3px); }
  70%       { transform: translateX(1px); }
}

@keyframes icon-rotate {
  0%, 100% { transform: rotate(0deg); }
  40%       { transform: rotate(20deg); }
  70%       { transform: rotate(10deg); }
}

@keyframes icon-blink {
  0%, 100% { opacity: 1; }
  40%       { opacity: 0.3; }
  70%       { opacity: 0.7; }
}

@keyframes icon-wiggle {
  0%, 100% { transform: rotate(0deg); }
  15%       { transform: rotate(-12deg); }
  35%       { transform: rotate(12deg); }
  55%       { transform: rotate(-6deg); }
  75%       { transform: rotate(6deg); }
}

@keyframes icon-grow {
  0%, 100% { transform: scaleY(1); }
  30%       { transform: scaleY(0.7); }
  60%       { transform: scaleY(1.1); }
}

@keyframes icon-shake {
  0%, 100% { transform: translateX(0); }
  20%       { transform: translateX(-3px); }
  40%       { transform: translateX(3px); }
  60%       { transform: translateX(-2px); }
  80%       { transform: translateX(2px); }
}

/* --- per-tab hover animations --- */
.tab-item[data-tab-id="workflows"]:hover       .tab-icon { animation: icon-spin   0.45s ease-out; }
.tab-item[data-tab-id="board"]:hover           .tab-icon { animation: icon-pop    0.35s ease-out; }
.tab-item[data-tab-id="schedules"]:hover       .tab-icon { animation: icon-tick   0.40s ease-out; }
.tab-item[data-tab-id="templates"]:hover       .tab-icon { animation: icon-pop    0.35s ease-out; }
.tab-item[data-tab-id="dashboard"]:hover       .tab-icon { animation: icon-pop    0.35s ease-out; }
.tab-item[data-tab-id="globalvariables"]:hover .tab-icon { animation: icon-bounce 0.40s ease-out; }
.tab-item[data-tab-id="chat"]:hover            .tab-icon { animation: icon-pulse  0.40s ease-out; }
.tab-item[data-tab-id="drive"]:hover           .tab-icon { animation: icon-spin   0.50s ease-out; }
.tab-item[data-tab-id="datatable"]:hover       .tab-icon { animation: icon-slide  0.35s ease-out; }
.tab-item[data-tab-id="credentials"]:hover     .tab-icon { animation: icon-rotate 0.40s ease-out; }
.tab-item[data-tab-id="vectorstores"]:hover    .tab-icon { animation: icon-pulse  0.40s ease-out; }
.tab-item[data-tab-id="mcp"]:hover             .tab-icon { animation: icon-blink  0.50s ease-out; }
.tab-item[data-tab-id="traces"]:hover          .tab-icon { animation: icon-wiggle 0.50s ease-out; }
.tab-item[data-tab-id="alerts"]:hover          .tab-icon { animation: icon-shake  0.45s ease-out; }
.tab-item[data-tab-id="analytics"]:hover       .tab-icon { animation: icon-grow   0.40s ease-out; }
.tab-item[data-tab-id="evals"]:hover           .tab-icon { animation: icon-shake  0.45s ease-out; }
.tab-item[data-tab-id="teams"]:hover           .tab-icon { animation: icon-bounce 0.40s ease-out; }
.tab-item[data-tab-id="logs"]:hover            .tab-icon { animation: icon-blink  0.50s ease-out; }

@media (prefers-reduced-motion: reduce) {
  .tab-icon {
    animation: none !important;
  }
}
</style>
