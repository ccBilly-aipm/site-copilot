// Generic Pi extension bridging per-turn allowed site tools over 127.0.0.1 loopback HTTP.
// Receives SITE_COPILOT_BRIDGE_URL, SITE_COPILOT_BRIDGE_TOKEN, and SITE_COPILOT_ALLOWED_TOOLS
// strictly for the current turn. Write/sensitive tools always return a confirmation UI card
// instead of executing directly.

const BRIDGE_URL = (process.env.SITE_COPILOT_BRIDGE_URL || "").replace(/\/$/, "");
const BRIDGE_TOKEN = process.env.SITE_COPILOT_BRIDGE_TOKEN || "";
const MAX_OUTPUT_CHARS = 8000;

interface ToolDescriptor {
  name: string;
  label?: string;
  description: string;
  risk: "read" | "write" | "sensitive";
  confirmation: "none" | "required";
  parameters?: Record<string, unknown>;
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

async function callSiteTool(name: string, args: Record<string, unknown>) {
  if (!BRIDGE_URL || !BRIDGE_TOKEN || !isLoopbackUrl(BRIDGE_URL)) {
    throw new Error("Site tool bridge is unavailable.");
  }
  const response = await fetch(`${BRIDGE_URL}/_internal/tool-call`, {
    method: "POST",
    redirect: "error",
    headers: {
      "Content-Type": "application/json",
      "X-Site-Copilot-Bridge-Token": BRIDGE_TOKEN,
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

export default function registerSiteCopilotTools(pi: PiExtensionApi) {
  let tools: ToolDescriptor[] = [];
  try {
    const parsed = JSON.parse(process.env.SITE_COPILOT_ALLOWED_TOOLS || "[]");
    if (Array.isArray(parsed)) tools = parsed;
  } catch {
    tools = [];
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
