// Run: node --test core/web/src/features/settings/agentEnforcementWords.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { enforcementWords } from "./agentEnforcementWords.ts";

describe("agent enforcement words", () => {
  it("says in words how case-tools-only is enforced, or that the agent will not start", () => {
    assert.match(enforcementWords({ enforced: true, enforced_by: "os-sandbox", detail: "" }), /OS sandbox/);
    assert.match(enforcementWords({ enforced: true, enforced_by: "cli-flags", detail: "" }), /CLI's own flags/);
    assert.match(enforcementWords({ enforced: false, enforced_by: "refused", detail: "" }), /will not be started/);
  });
});
