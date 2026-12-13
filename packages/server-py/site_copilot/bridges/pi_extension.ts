// Generic Pi extension bridging per-turn allowed site tools over 127.0.0.1 loopback HTTP.
// Reads per-turn bridge context strictly from the 0o600 bridge-context.json file inside
// PI_CODING_AGENT_DIR (never from argv or process.env tokens). Write/sensitive tools always
// return a confirmation UI card instead of executing directly.

import { readFileSync } from "node:fs";
import { join } from "node:path";

const MAX_OUTPUT_CHARS = 8000;

interface ToolDescriptor {
  name: string;
  label?: string;
  description: string;
  risk: "read" | "write" | "sensitive";
  confirmation: "none" | "required";
  parameters?: Record<string, unknown>;
}

interface BridgeContextFile {
  bridge_url?: string;
  bridge_token?: string;
  allowed_tools?: ToolDescriptor[];
}

interface PiExtensionApi {
  registerTool(def: {
    name: string;
    label: string;
    description: string;
    parameters: Record<string, unknown>;
    execute: (id: string, args: Record<string, unknown>) => Promise<{
      content: Array<{ type: "text"; text: string }>;
      details?: Record<string, unknown>;
      terminate?: boolean;
    }>;
  }): void;
}

function loadBridgeContext(): BridgeContextFile {
  const agentDir = process.env.PI_CODING_AGENT_DIR || "";
  if (!agentDir) return {};
  try {
    const raw = readFileSync(join(agentDir, "bridge-context.json"), "utf8");
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? (parsed as BridgeContextFile) : {};
  } catch {
    return {};
  }
}

function isLoopbackUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw);
    return (
      parsed.protocol === "http:" &&
      (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost" || parsed.hostname === "::1")
    );
  } catch {
    return false;
  }
}

export default function registerSiteCopilotTools(pi: PiExtensionApi) {
  const ctx = loadBridgeContext();
  const bridgeUrl = String(ctx.bridge_url || "").replace(/\/$/, "");
  const bridgeToken = String(ctx.bridge_token || "");
  const tools = Array.isArray(ctx.allowed_tools) ? ctx.allowed_tools : [];

  async function callSiteTool(name: string, args: Record<string, unknown>) {
    if (!bridgeUrl || !bridgeToken || !isLoopbackUrl(bridgeUrl)) {
      throw new Error("Site tool bridge is unavailable.");
    }
    const response = await fetch(`${bridgeUrl}/_internal/tool-call`, {
      method: "POST",
      redirect: "error",
      headers: {
        "Content-Type": "application/json",
        "X-Site-Copilot-Bridge-Token": bridgeToken,
      },
      body: JSON.stringify({ name, arguments: args || {} }),
      signal: AbortSignal.timeout(30000),
    });
    const text = await response.text();
    let data: Record<string, unknown> = {};
    try {
      data = text ? (JSON.parse(text) as Record<string, unknown>) : {};
    } catch {
      data = { output_text: text };
    }
    if (!response.ok) {
      throw new Error(String(data.detail || "Site tool call failed."));
    }
    return data;
  }

  const registered = new Set<string>();
  for (const tool of tools) {
    if (!tool || typeof tool.name !== "string" || !/^[a-z][a-z0-9_]{0,79}$/.test(tool.name)) {
      continue;
    }
    if (registered.has(tool.name)) continue;
    registered.add(tool.name);

    pi.registerTool({
      name: tool.name,
      label: tool.label || tool.name,
      description: tool.description || tool.name,
      parameters: tool.parameters || { type: "object", properties: {}, additionalProperties: false },
      async execute(_id, args) {
        const payload = await callSiteTool(tool.name, args || {});
        let outputText = String(payload.output_text || "");
        if (outputText.length > MAX_OUTPUT_CHARS) {
          outputText = `${outputText.slice(0, MAX_OUTPUT_CHARS)}\n...[truncated]`;
        }
        const confirmCard = payload.confirm_card as Record<string, unknown> | undefined;
        if (payload.status === "needs_confirmation" && confirmCard) {
          return {
            content: [{ type: "text", text: outputText || "Awaiting user confirmation." }],
            details: { ui: confirmCard },
            terminate: true,
          };
        }
        return {
          content: [{ type: "text", text: outputText }],
        };
      },
    });
  }
}
