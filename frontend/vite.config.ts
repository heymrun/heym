import vue from "@vitejs/plugin-vue";
import fs from "node:fs";
import type { ClientRequest, IncomingMessage, ServerResponse } from "node:http";
import type { Socket } from "node:net";
import path from "node:path";
import { fileURLToPath, URL } from "node:url";
import { defineConfig, type ProxyOptions } from "vite";

const apiTarget = process.env.VITE_API_TARGET || "http://localhost:10105";

const getVersion = (): string => {
  const versionCandidates = [
    path.resolve(process.cwd(), "VERSION"),
    path.resolve(process.cwd(), "../VERSION"),
    path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../VERSION"),
  ];

  for (const versionPath of versionCandidates) {
    try {
      return fs.readFileSync(versionPath, "utf-8").trim();
    } catch {
      continue;
    }
  }

  return "0.1.0";
};

const APP_VERSION = process.env.APP_VERSION || getVersion();

const publicUrl = process.env.FRONTEND_URL ? new URL(process.env.FRONTEND_URL) : undefined;

function setProxyHeaders(proxyReq: ClientRequest, req: IncomingMessage): void {
  if (process.env.TRUST_PROXY_HEADERS?.toLowerCase() === "true") return;
  for (const header of [
    "forwarded",
    "x-forwarded-host",
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-real-ip",
    "cf-connecting-ip",
  ]) {
    proxyReq.removeHeader(header);
  }
  if (req.socket.remoteAddress) {
    proxyReq.setHeader("X-Forwarded-For", req.socket.remoteAddress);
  }
  if (publicUrl?.protocol === "https:") proxyReq.setHeader("X-Forwarded-Proto", "https");
}

const apiProxyOptions: ProxyOptions = {
  target: apiTarget,
  changeOrigin: true,
  ws: true,
  configure: (proxy) => {
    proxy.on("proxyReq", setProxyHeaders);
    proxy.on("proxyReqWs", (proxyReq: ClientRequest, req: IncomingMessage) => {
      setProxyHeaders(proxyReq, req);
      // The collab socket compares Origin with the host the browser connected to.
      if (req.headers.host) proxyReq.setHeader("Host", req.headers.host);
    });
    // Vite would answer 500, which reads as a failure of Heym and not as a backend that restarts.
    proxy.on("error", (_error: Error, _req: IncomingMessage, res: ServerResponse | Socket) => {
      if ("writeHead" in res && !res.headersSent) res.writeHead(502, { "Content-Type": "text/plain" }).end();
    });
    proxy.on("proxyRes", (proxyRes: IncomingMessage, _req: IncomingMessage, res: ServerResponse) => {
      delete proxyRes.headers["transfer-encoding"];
      // A backend that stops in the middle of an answer must not leave the browser waiting for it.
      proxyRes.on("close", () => {
        if (!proxyRes.complete) res.destroy();
      });
    });
  },
};

const proxyConfig: Record<string, ProxyOptions> = {
  "/api": apiProxyOptions,
  "/.well-known/oauth-authorization-server": apiProxyOptions,
  "/.well-known/agent-card.json": apiProxyOptions,
  "/authorize": apiProxyOptions,
  "/token": apiProxyOptions,
  "/register": {
    ...apiProxyOptions,
    bypass: (req): string | undefined => {
      if (req.method === "GET" && req.headers.accept?.includes("text/html")) {
        return "/index.html";
      }
    },
  },
};

const heymDevHeaders = {
  "X-Heym-Agent": "heym.run",
  Server: "heym.run",
};

export default defineConfig({
  plugins: [vue()],
  define: {
    "import.meta.env.VITE_APP_VERSION": JSON.stringify(APP_VERSION),
  },
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    port: 4017,
    host: "0.0.0.0",
    headers: heymDevHeaders,
    proxy: proxyConfig,
  },
  preview: {
    port: 4017,
    host: "0.0.0.0",
    allowedHosts: publicUrl ? [publicUrl.hostname] : [],
    cors: false,
    headers: heymDevHeaders,
    proxy: proxyConfig,
  },
});
