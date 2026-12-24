import type { Component } from "vue";
import {
  Activity,
  BellRing,
  BookOpen,
  Bot,
  Brain,
  CalendarClock,
  Database,
  FlaskConical,
  Globe,
  History,
  LayoutGrid,
  MessageCircle,
  Server,
  Settings,
  Sparkles,
  Split,
  Workflow,
} from "lucide-vue-next";

import A2aScene from "@/features/welcome-tour/components/scenes/A2aScene.vue";
import AgentScene from "@/features/welcome-tour/components/scenes/AgentScene.vue";
import AlertScene from "@/features/welcome-tour/components/scenes/AlertScene.vue";
import BrowserScene from "@/features/welcome-tour/components/scenes/BrowserScene.vue";
import BuildScene from "@/features/welcome-tour/components/scenes/BuildScene.vue";
import ChatScene from "@/features/welcome-tour/components/scenes/ChatScene.vue";
import ControlScene from "@/features/welcome-tour/components/scenes/ControlScene.vue";
import EvalScene from "@/features/welcome-tour/components/scenes/EvalScene.vue";
import KnowledgeScene from "@/features/welcome-tour/components/scenes/KnowledgeScene.vue";
import McpScene from "@/features/welcome-tour/components/scenes/McpScene.vue";
import MemoryScene from "@/features/welcome-tour/components/scenes/MemoryScene.vue";
import RouterScene from "@/features/welcome-tour/components/scenes/RouterScene.vue";
import RunScene from "@/features/welcome-tour/components/scenes/RunScene.vue";
import ScreensScene from "@/features/welcome-tour/components/scenes/ScreensScene.vue";
import SettingsScene from "@/features/welcome-tour/components/scenes/SettingsScene.vue";
import SkillScene from "@/features/welcome-tour/components/scenes/SkillScene.vue";
import TraceScene from "@/features/welcome-tour/components/scenes/TraceScene.vue";
import WelcomeScene from "@/features/welcome-tour/components/scenes/WelcomeScene.vue";

export interface WelcomeTourSlide {
  /** Where in Heym this is. */
  place: string;
  icon: Component;
  title: string;
  description: string;
  scene: Component;
}

export const WELCOME_TOUR_SLIDES: readonly WelcomeTourSlide[] = [
  {
    place: "Quick tour",
    icon: Sparkles,
    title: "Welcome to Heym",
    description:
      "Build AI agents and automations that work with the tools you already use, and run them with confidence.",
    scene: WelcomeScene,
  },
  {
    place: "Canvas",
    icon: Workflow,
    title: "Build on a canvas",
    description:
      "Place your steps and connect them. Or describe what you need, and the AI Assistant builds the workflow for you.",
    scene: BuildScene,
  },
  {
    place: "Agents",
    icon: Bot,
    title: "Agents that get the job done",
    description:
      "Give an agent skills, MCP servers and memory, and connect other nodes as its tools. It picks what it needs for each task.",
    scene: AgentScene,
  },
  {
    place: "Skills",
    icon: BookOpen,
    title: "Teach your agents new skills",
    description:
      "A skill holds the instructions and files for one job. Describe it and AI Build writes it, or drop in one you already have.",
    scene: SkillScene,
  },
  {
    place: "Agent memory",
    icon: Brain,
    title: "Memory that connects the facts",
    description:
      "An agent keeps what it learns as a graph of people, companies and things, and how they belong together. You can see and edit every fact.",
    scene: MemoryScene,
  },
  {
    place: "Vectors",
    icon: Database,
    title: "Answers from your own documents",
    description:
      "Upload PDFs, spreadsheets, images or recordings once. Agents and Chat find the answer in them and name the source.",
    scene: KnowledgeScene,
  },
  {
    place: "Model Router",
    icon: Split,
    title: "The right model for every request",
    description:
      "Say in plain words what each of your models is good at. Then choose Auto, and Heym picks the one that fits each request.",
    scene: RouterScene,
  },
  {
    place: "Chat",
    icon: MessageCircle,
    title: "Just ask in Chat",
    description:
      "Describe a job, and Chat builds the workflow, tests it and fixes it. It also runs your workflows and works with your files.",
    scene: ChatScene,
  },
  {
    place: "Browser agent",
    icon: Globe,
    title: "An agent with its own browser",
    description:
      "It uses websites signed in as you: it clicks, fills in forms and saves files. You watch it live and approve what it sends.",
    scene: BrowserScene,
  },
  {
    place: "MCP / A2A",
    icon: Server,
    title: "MCP in both directions",
    description:
      "Your agents use any MCP server, and Claude, ChatGPT or Gemini use your workflows. Both sides sign in with OAuth.",
    scene: McpScene,
  },
  {
    place: "MCP / A2A",
    icon: Server,
    title: "Agents work together over A2A",
    description:
      "Agents from other platforms hand a task to the Heym Agent in plain language. They follow every step and get the answer back.",
    scene: A2aScene,
  },
  {
    place: "Triggers",
    icon: CalendarClock,
    title: "Let workflows run on their own",
    description:
      "Start them on a schedule, when an email arrives, with an API call or from Chat. Heym runs them day and night.",
    scene: RunScene,
  },
  {
    place: "History",
    icon: History,
    title: "See every step, approve what matters",
    description:
      "Follow each run from start to finish. An agent can pause and ask for your approval before it goes on.",
    scene: ControlScene,
  },
  {
    place: "Traces",
    icon: Activity,
    title: "Look inside every AI call",
    description:
      "Traces show what the model was asked, which tools it called and what it answered, with the time, tokens and cost.",
    scene: TraceScene,
  },
  {
    place: "Evals",
    icon: FlaskConical,
    title: "Test your prompts and agents",
    description:
      "Write the cases that matter and compare models side by side. For agents, Evals also checks the tools, speed and cost of real runs.",
    scene: EvalScene,
  },
  {
    place: "Alerts",
    icon: BellRing,
    title: "Know when something needs you",
    description:
      "Set a limit for errors, run time, AI cost or run count. When a workflow crosses it, Heym tells you in Slack, by email or anywhere you like.",
    scene: AlertScene,
  },
  {
    place: "More screens",
    icon: LayoutGrid,
    title: "Everything in one menu",
    description:
      "Boards that run workflows, dashboards from your data, tables, files, templates, credentials and teams.",
    scene: ScreensScene,
  },
  {
    place: "Settings",
    icon: Settings,
    title: "Make Heym yours",
    description:
      "Write rules that Chat and the AI Assistant always follow, and choose your AI model and voice. Admins add single sign-on for the whole team.",
    scene: SettingsScene,
  },
];
