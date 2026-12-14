import assert from "node:assert/strict";
import test from "node:test";
import {
  canStartAgentRun,
  confinementBadgeLabel,
  isAgentRunInFlight,
  runStatusLabel,
  validatePrivilegeOverrideInput,
} from "./agentRuns.ts";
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

test("validatePrivilegeOverrideInput requires both reason and items", () => {
  assert.equal(validatePrivilegeOverrideInput("", [1]).ok, false);
  assert.equal(validatePrivilegeOverrideInput("   ", [1]).ok, false);
  assert.equal(validatePrivilegeOverrideInput("Need review", []).ok, false);
  assert.equal(validatePrivilegeOverrideInput("Counsel-directed review", [42]).ok, true);
});
