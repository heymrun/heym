import type { ReleaseEntry } from "@/features/release-tour/releaseTour.types";

/**
 * Source of truth for release notes and the tour that announces them.
 *
 * Adding a feature: append a section, list its id in `sectionOrder`, give it
 * `tour` metadata with a unique `tourVisual` key, and register a matching
 * visual component in `tourVisuals.ts`. Releases ship with `tourEnabled: true`,
 * so the tour opens as soon as the work merges; set it to `false` only to hold
 * a release back on purpose.
 *
 * No revision to bump: the stored id is derived from the slide ids, so changing
 * `sectionOrder` re-marks the release unseen and the tour reopens on its own.
 *
 * The registry keeps only the five most recently published sections. When a sixth
 * arrives, drop the oldest one along with its visual component and its registration
 * in `tourVisuals.ts`, and trim any release entry left without sections.
 */
export const RELEASE_REGISTRY: ReleaseEntry[] = [
  {
    releaseId: "2026.42",
    publishedAt: new Date("2026-12-07T12:00:00Z"),
    headline: "Knowledge bases in clarification cards, regenerated replies, suggested prompts, and files and web pages in Chat",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Choose or create a vector store while planning a RAG request, regenerate a reply, take the suggested next message, and have Chat make files and read web pages.",
      tourEnabled: true,
      sectionOrder: ["clarify-knowledge-bases", "chat-regenerate-next-prompt", "chat-files-and-pages"],
    },
    sections: [{
      id: "clarify-knowledge-bases",
      title: "Choose a knowledge base",
      blocks: [{
        type: "prose",
        markdown: "Heym Chat, AI Builder and Heym Work Chat offer accessible knowledge bases when a RAG request needs a source. **Create Vector Store** opens the same form as the Vector Stores or Knowledge page. Saving selects the new store in the clarification card so you can submit your answers and continue. AI Assistant replies also use tighter spacing between paragraphs and list items.",
      }],
      tour: {
        description: "Choose an existing knowledge base or create one from the clarification card.",
        useCases: ["Point a RAG workflow at the company handbook", "Choose a shared store for a policy question", "Create a vector store while planning a new workflow"],
        tourVisual: "clarify-knowledge-bases",
        docTarget: { categoryId: "tabs", slug: "vectorstores-tab", title: "Vector Stores" },
      },
    }, {
      id: "chat-regenerate-next-prompt",
      title: "Regenerate replies, take the next prompt",
      blocks: [{
        type: "prose",
        markdown: "**Regenerate** under the latest reply in Chat writes a new answer to the same message and keeps the earlier one: the arrows next to it switch between versions, and your next message continues from the version shown. Actions a reply already took, such as running or saving a workflow or changing a board, never run again: a reply that acted asks first and lists them, and its new answer gets read-only tools. When a reply finishes, the message field suggests a likely next message in grey, in the language you write in, and a reply that finished in the background has one ready when you open the chat. **Tab** takes it so you can edit it, **Escape** dismisses it, and nothing is sent until you press Enter. Heym Work's Chat has both.",
      }],
      tour: {
        description: "Get a new answer without repeating what the old one did, and continue with a suggested next message.",
        useCases: ["Ask for a shorter or clearer answer to the same question", "Compare two answers and continue from the better one", "Follow up on a run report with one key press"],
        tourVisual: "chat-regenerate-next-prompt",
        docTarget: { categoryId: "tabs", slug: "chat-tab", title: "Chat" },
      },
    }, {
      id: "chat-files-and-pages",
      title: "Make files and read web pages in Chat",
      blocks: [{
        type: "prose",
        markdown: "Ask Chat for a file and it makes one: PDF, Word, Excel, CSV, Markdown, HTML or text, saved to Drive with a link. \"Turn these two photos into one PDF\" puts each photo on its own page, and a table becomes an Excel sheet with a bold header row. Give Chat a web address and it opens the page in a browser and reads all of its text, so you can summarize an article or turn it into a document without copying anything. Heym Work's Chat and MCP `heym_chat` have both.",
      }],
      tour: {
        description: "Get PDF, Word and Excel files from a chat message, and let Chat read the web pages you share.",
        useCases: ["Combine photos of receipts into one PDF", "Put a table from the conversation into Excel", "Turn a web article into a Word document"],
        tourVisual: "chat-files-and-pages",
        docTarget: { categoryId: "reference", slug: "file-analysis", title: "File Analysis" },
      },
    }],
  },

  {
    releaseId: "2026.41",
    publishedAt: new Date("2026-12-03T12:00:00Z"),
    headline: "OAuth Login for remote MCP servers",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Sign in to a remote MCP server from the Agent and MCP Call connections.",
      tourEnabled: true,
      sectionOrder: ["mcp-oauth-login"],
    },
    sections: [{
      id: "mcp-oauth-login",
      title: "OAuth Login for remote MCP",
      blocks: [
        { type: "prose", markdown: "SSE and Streamable HTTP connections on an **Agent** and on **MCP Call** now have **OAuth Login** next to **Fetch tools**. The sign-in opens in a popup and is saved as a credential: `{agent name} - {MCP name}` for an agent, and `{MCP name} - login` otherwise. Share that credential the same way as any other. The workflow stores only the credential id." },
      ],
      tour: {
        description: "Sign in to a remote MCP server without pasting a token into headers.",
        useCases: ["Connect an agent to an MCP server that asks you to sign in", "Call one tool on that server from MCP Call", "Sign out by deleting the credential"],
        tourVisual: "mcp-oauth-login",
        docTarget: { categoryId: "nodes", slug: "mcp-call-node", title: "MCP Call" },
      },
    }],
  },

  {
    releaseId: "2026.40",
    publishedAt: new Date("2026-12-02T12:00:00Z"),
    headline: "Canvas bulk pin and history re-run bar",
    releaseTour: {
      label: "New in Heym",
      introTitle: "New in this release",
      introDescription: "Bulk pin all nodes with one keypress and re-run past executions with or without their recorded outputs.",
      tourEnabled: true,
      sectionOrder: ["history-rerun-bar"],
    },
    sections: [{
      id: "history-rerun-bar",
      title: "Canvas bulk pin and history re-run bar",
      blocks: [
        { type: "prose", markdown: "Press **P** on an empty canvas (with no node selected) to pin every node that has successful output — or press **P** again to unpin all pinned nodes in one undoable step. Multi-selection supports **P** the same way." },
        { type: "prose", markdown: "After bringing a run onto the canvas from **Execution History**, a dismissible bar at the bottom-center offers an orange **Re-run** button to replay the run's inputs and a **Re-run with Data** button that ephemerally pins recorded outputs for that single run without modifying your saved workflow. When the history run contains failed nodes, **Re-run with Data** lets you choose whether to re-run failed nodes or keep their recorded output." },
      ],
      tour: {
        description: "Bulk toggle pinned data with P on empty canvas, and re-run history runs with ephemeral pinned outputs.",
        useCases: ["Fix one failed node from Execution History and re-run only from the failure point", "Pin or clear all node outputs on the canvas with a single P keypress", "Replay a production run's inputs directly from the canvas without leaving stale pins behind"],
        tourVisual: "history-rerun-bar",
        docTarget: { categoryId: "reference", slug: "execution-history", title: "Execution History" },
      },
    }],
  },
];
