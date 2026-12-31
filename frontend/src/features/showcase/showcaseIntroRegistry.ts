import type { ShowcaseContext } from "@/features/showcase/showcase.types";

export interface ShowcaseIntroContent {
  title: string;
  description: string;
}

/**
 * The picture of each screen, by its base name in `public/features/nav` (made by
 * `bun run nav-previews`). The exhaustive Record makes a screen without one a compile error
 * rather than a 404 at runtime.
 */
export const SHOWCASE_INTRO_PREVIEW_BY_CONTEXT: Record<ShowcaseContext, string> = {
  "dashboard:workflows": "workflows",
  "dashboard:board": "board",
  "dashboard:templates": "templates",
  "dashboard:globalvariables": "globalvariables",
  "dashboard:chat": "chat",
  "dashboard:drive": "drive",
  "dashboard:datatable": "datatable",
  "dashboard:schedules": "schedules",
  "dashboard:credentials": "credentials",
  "dashboard:vectorstores": "vectorstores",
  "dashboard:mcp": "mcp",
  "dashboard:traces": "traces",
  "dashboard:alerts": "alerts",
  "dashboard:analytics": "analytics",
  "dashboard:dashboard": "dashboard",
  evals: "evals",
  "dashboard:teams": "teams",
  "dashboard:logs": "logs",
  docs: "docs",
  editor: "editor",
};

export const SHOWCASE_INTRO_CONTENT_BY_CONTEXT: Record<ShowcaseContext, ShowcaseIntroContent> = {
  "dashboard:workflows": {
    title: "Build faster in Workflows",
    description: "Pick a workflow to preview its trigger, last run, and steps beside the list. Filter by status, run it without leaving the page, and use folders to keep production automations clean.",
  },
  "dashboard:board": {
    title: "Run work through an agentic board",
    description:
      "Move cards through columns to trigger workflow chains with the card's full context. Results come back to the card — green means done.",
  },
  "dashboard:templates": {
    title: "Start from proven templates",
    description: "Use ready-made workflow patterns to reduce setup time and keep team implementations consistent.",
  },
  "dashboard:globalvariables": {
    title: "Centralize shared values",
    description: "Store reusable values once and reference them across workflows to avoid duplicated configuration drift.",
  },
  "dashboard:chat": {
    title: "Use chat for rapid iteration",
    description: "Ask quick questions, test ideas, and move to the editor once your workflow shape is clear.",
  },
  "dashboard:credentials": {
    title: "Manage secrets safely",
    description: "Keep provider keys and tokens centralized so workflows can reuse secure connections without exposing raw secrets.",
  },
  "dashboard:vectorstores": {
    title: "Power retrieval-based workflows",
    description: "Prepare vector stores for grounded AI responses, semantic search, and scalable RAG pipelines.",
  },
  "dashboard:mcp": {
    title: "Connect external tool ecosystems",
    description: "Configure MCP connections so agents can use structured tools and perform actions beyond static prompting.",
  },
  "dashboard:traces": {
    title: "Understand execution behavior",
    description: "Inspect trace-level details to debug outcomes, compare runs, and improve workflow reliability.",
  },
  "dashboard:alerts": {
    title: "Get told before someone asks",
    description: "Set thresholds on errors, duration, cost, and run count, then let Heym tell you when a window crosses them.",
  },
  "dashboard:analytics": {
    title: "Track platform performance",
    description: "Monitor adoption and execution trends to decide what to optimize next with real usage signals.",
  },
  "dashboard:dashboard": {
    title: "Build your own dashboards",
    description: "Assemble chart widgets backed by workflows so the metrics you care about are visible at a glance.",
  },
  "dashboard:teams": {
    title: "Scale collaboration cleanly",
    description: "Share workflows and resources by team to reduce manual access work and keep ownership clear.",
  },
  "dashboard:logs": {
    title: "Diagnose system-level issues",
    description: "Use logs when failures are environmental or infrastructure-related and need deeper runtime visibility.",
  },
  "dashboard:drive": {
    title: "Manage generated files",
    description: "Review, download, and share workflow outputs with secure links and controlled access options.",
  },
  "dashboard:datatable": {
    title: "Work with structured data natively",
    description: "Create typed tables and drive them directly from workflows for repeatable read/write operations.",
  },
  "dashboard:schedules": {
    title: "See your automation schedule",
    description: "View all active cron workflows on a day, week, or month calendar. Click any block to jump straight to the canvas.",
  },
  evals: {
    title: "Benchmark quality with confidence",
    description: "Run repeatable suites to compare prompt and model changes before shipping critical workflow updates.",
  },
  docs: {
    title: "Get in-app guidance quickly",
    description: "Browse concise references and jump deeper only when needed, without leaving your current product flow.",
  },
  editor: {
    title: "Design and debug on canvas",
    description: "Compose nodes visually, execute quickly, and refine behavior with immediate feedback in one workspace.",
  },
};

export function getShowcaseIntroPreview(context: ShowcaseContext | null, isDark: boolean): string | null {
  if (!context) return null;
  return `/features/nav/${SHOWCASE_INTRO_PREVIEW_BY_CONTEXT[context]}-${isDark ? "dark" : "light"}.webp`;
}

export function getShowcaseIntroContent(context: ShowcaseContext | null): ShowcaseIntroContent | null {
  if (!context) return null;
  return SHOWCASE_INTRO_CONTENT_BY_CONTEXT[context] ?? null;
}

export function getShowcaseIntroScreenKey(context: ShowcaseContext | null): string | null {
  if (!context) return null;
  return context.replace(/[:/]/g, "_");
}
