import assert from "node:assert/strict";
import test from "node:test";
import {
  agentAuthMethod,
  canContinueRun,
  canStartAgentRun,
  agentReady,
  confinementBadgeLabel,
  confinementWords,
  runTitle,
  runTone,
  isAgentRunInFlight,
  runStatusLabel,
} from "./agentRuns.ts";
import {
  CONNECT_AGENTS,
  accessWords,
  addCommand,
  isUnencryptedRemote,
  providerWords,
  removeCommand,
  tokenCommand,
} from "../settings/agentConnect.ts";
import type { AgentRegistryEntry } from "./types.ts";

const baseAgent: AgentRegistryEntry = {
  id: "claude",
  display_name: "Claude Code",
  binary_name: "claude",
  provider_name: "Anthropic",
  docs_url: "https://docs.anthropic.com",
  pinned_version: "2.x",
  env_api_key_name: "ANTHROPIC_API_KEY",
  available: true,
  binary_path: "/usr/local/bin/claude",
  api_key_present: true,
  enforcement: {
    case_tools_only: {
      enforced: true,
      enforced_by: "os-sandbox",
      detail: "Linux Landlock active",
    },
    scratch_file_tools: {
      enforced: true,
      enforced_by: "os-sandbox",
      detail: "Linux Landlock active",
    },
  },
};

test("isAgentRunInFlight returns true only for queued and running", () => {
  assert.equal(isAgentRunInFlight("queued"), true);
  assert.equal(isAgentRunInFlight("running"), true);
  assert.equal(isAgentRunInFlight("completed"), false);
  assert.equal(isAgentRunInFlight("failed"), false);
  assert.equal(isAgentRunInFlight("cancelled"), false);
  assert.equal(isAgentRunInFlight("refused"), false);
  assert.equal(isAgentRunInFlight(undefined), false);
});

test("confinementBadgeLabel returns text labels for every state", () => {
  assert.equal(confinementBadgeLabel("os-sandbox"), "OS sandbox");
  assert.equal(confinementBadgeLabel("cli-flags"), "CLI flags");
  assert.equal(confinementBadgeLabel("refused"), "Blocked");
});

test("a run says in plain words how it is held in, how it ended and what it was asked", () => {
  assert.equal(confinementWords("os-sandbox"), "Runs in a closed sandbox");
  assert.equal(confinementWords("refused"), "Cannot be confined on this computer");
  assert.deepEqual([runTone("completed"), runTone("cancelled"), runTone("running"), runTone("refused")], ["ok", "neutral", "info", "bad"]);
  assert.equal(runTitle("Find the memo\nand who signed it"), "Find the memo");
  assert.equal(runTitle("a".repeat(120)).length, 89);
});

test("agentReady says what is missing", () => {
  const agent = (over: object) => ({ available: true, ...over }) as Parameters<typeof agentReady>[0];
  assert.equal(agentReady(agent({ available: false })).words, "Not installed");
  assert.equal(agentReady(agent({})).words, "Sign in first");
  assert.equal(agentReady(agent({ auth: { signed_in: true } })).words, "Ready");
});

test("runStatusLabel maps all statuses to readable labels", () => {
  assert.equal(runStatusLabel("queued"), "Queued");
  assert.equal(runStatusLabel("running"), "Running");
  assert.equal(runStatusLabel("completed"), "Completed");
  assert.equal(runStatusLabel("failed"), "Failed");
  assert.equal(runStatusLabel("cancelled"), "Cancelled");
  assert.equal(runStatusLabel("refused"), "Refused");
});

test("canStartAgentRun checks availability, prompt, and enforcement", () => {
  assert.equal(canStartAgentRun(baseAgent, "Review claims", false).ok, true);
  assert.equal(canStartAgentRun(baseAgent, "   ", false).ok, false);
  assert.equal(
    canStartAgentRun({ ...baseAgent, available: false }, "Review claims", false).ok,
    false,
  );
  const blocked: AgentRegistryEntry = {
    ...baseAgent,
    enforcement: {
      ...baseAgent.enforcement,
      scratch_file_tools: {
        enforced: false,
        enforced_by: "refused",
        detail: "No OS sandbox available",
      },
    },
  };
  assert.equal(canStartAgentRun(blocked, "Review claims", false).ok, true);
  const res = canStartAgentRun(blocked, "Review claims", true);
  assert.equal(res.ok, false);
  assert.match(res.reason, /OS sandbox/);
});

test("a finished or stopped run can be continued, others cannot", () => {
  assert.deepEqual((["completed", "failed", "cancelled"] as const).map(canContinueRun), [true, true, true]);
  assert.deepEqual((["queued", "running", "refused"] as const).map(canContinueRun), [false, false, false]);
});

test("agentAuthMethod prefers an API key over a sign-in", () => {
  assert.equal(agentAuthMethod(baseAgent), "api_key");
  assert.equal(
    agentAuthMethod({ ...baseAgent, api_key_present: false, auth: { signed_in: true } } as AgentRegistryEntry),
    "subscription",
  );
  assert.equal(agentAuthMethod(undefined), "api_key");
});

test("agent commands use this installation's address and only name the token variable", () => {
  const origin = "https://cases.example.test";
  assert.equal(
    addCommand("claude", origin),
    "claude mcp add --transport http --scope user cortex-case 'https://cases.example.test/mcp' --header 'Authorization: Bearer ${CASEORG_MCP_TOKEN}'",
  );
  assert.equal(
    addCommand("codex", origin),
    "codex mcp add cortex-case --url 'https://cases.example.test/mcp' --bearer-token-env-var CASEORG_MCP_TOKEN",
  );
  assert.equal(
    addCommand("gemini", "http://127.0.0.1:41234"),
    "gemini mcp add --transport http --scope user --header 'Authorization: Bearer ${CASEORG_MCP_TOKEN}' cortex-case 'http://127.0.0.1:41234/mcp'",
  );
  assert.equal(removeCommand("codex"), "codex mcp remove cortex-case");
  assert.equal(removeCommand("claude"), "claude mcp remove --scope user cortex-case");
  assert.match(tokenCommand("posix"), /^read -rs /);
  assert.match(tokenCommand("powershell"), /AsSecureString/);
});

test("the connection says which cases it covers and where material goes", () => {
  assert.match(accessWords("C1"), /case C1 only/);
  assert.match(accessWords(null), /every case/);
  for (const { id, provider } of CONNECT_AGENTS) assert.match(providerWords(id), new RegExp(provider));
  assert.equal(isUnencryptedRemote("http://192.0.2.5:8080"), true);
  assert.equal(isUnencryptedRemote("http://127.0.0.1:41234"), false);
  assert.equal(isUnencryptedRemote("http://[::1]:41234"), false);
  assert.equal(isUnencryptedRemote("https://cases.example.test"), false);
});
