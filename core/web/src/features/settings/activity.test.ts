// Run: node --test core/web/src/features/settings/activity.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { activityPath, detailWords, personWords, targetWords } from "./activity.ts";

describe("activity log words", () => {
  it("builds the list path from the filters, leaving empty ones out", () => {
    assert.equal(activityPath({}), "settings/activity");
    assert.equal(activityPath({ case: "C1", action: " ", person: "" }, 1), "settings/activity?case=C1");
    assert.equal(
      activityPath({ action: "backup", from: "2026-12-01", to: "2026-12-08" }, 3, 20),
      "settings/activity?action=backup&from=2026-12-01&to=2026-12-08&page=3&page_size=20",
    );
  });

  it("says who, even without a person", () => {
    assert.equal(personWords({ person: "owner", action: "auth.sign_in" }), "owner");
    assert.equal(personWords({ person: null, action: "app.upgrade" }), "The app");
    assert.equal(personWords({ person: "owner", action: "auth.sign_in_failed" }), "Someone, as “owner”");
    assert.equal(personWords({ person: "owner", action: "auth.sign_in_wait" }), "Someone, as “owner”");
  });

  it("names the thing acted on", () => {
    assert.equal(targetWords({ target_label: "EV-0042", target_type: "documents.evidenceitem", target_id: "4" }), "EV-0042");
    assert.equal(targetWords({ target_label: null, target_type: "backup", target_id: "7" }), "backup 7");
    assert.equal(targetWords({ target_label: null, target_type: null, target_id: null }), "");
  });

  it("writes hosted or local AI in words, and skips ids", () => {
    assert.equal(detailWords({ hosted: true, profile: "Claude", run: "q-1" }), "sent to a hosted AI (outside this computer) · AI: Claude");
    assert.equal(detailWords({ hosted: false }), "local AI (on this computer)");
    assert.equal(detailWords({ change: "profile_added", fields: ["api_key_env", "name"] }), "profile added · changed: api key env, name");
    assert.equal(detailWords({ grant: 3, change_id: 9 }), "");
    assert.equal(detailWords({}), "");
  });
});
