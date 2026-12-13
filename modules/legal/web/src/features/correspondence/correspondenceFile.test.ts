import assert from "node:assert/strict";
import { afterEach, it } from "node:test";
import { setApiBase } from "@caseorg/api-client/api";
import { correspondenceFileUrl, uploadCorrespondenceVersion } from "./api.ts";

afterEach(() => setApiBase(""));

it("opens the attached vault version on the configured API server", () => {
  setApiBase("https://example.test/cases");
  const file = { label: "COR 12", version: 3, title: "Signed letter", kind: "pdf", original_name: "letter.pdf" };
  assert.equal(
    correspondenceFileUrl("C1", 42, file),
    "https://example.test/cases/api/proceedings/C1/evidence/COR%2012/versions/3/file?copy=original",
  );
});

it("only uses generated Word text when there is no attached file", () => {
  assert.equal(correspondenceFileUrl("C1", 42, { restricted: true }), null);
  assert.equal(correspondenceFileUrl("C1", 42, null), "/api/proceedings/C1/case-correspondence/42/download");
});

it("targets a historical body by version ID without changing attachment routing", () => {
  assert.equal(correspondenceFileUrl("C1", 42, null, 99), "/api/proceedings/C1/case-correspondence/42/versions/99/download");
  assert.equal(correspondenceFileUrl("C1", 42, { restricted: true }, 99), null);
  const file = { label: "EV1", version: 2, title: "Letter", kind: "pdf", original_name: "letter.pdf" };
  assert.equal(correspondenceFileUrl("C1", 42, file, 99), correspondenceFileUrl("C1", 42, file));
});

it("uploads one external letter edit with its retry key, stage and summary", async (t) => {
  const doc = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", { value: { cookie: "" }, configurable: true });
  t.after(() => {
    if (doc) Object.defineProperty(globalThis, "document", doc);
    else Reflect.deleteProperty(globalThis, "document");
  });
  const sent: FormData[] = [];
  setApiBase("https://example.test/cases");
  const fetch = t.mock.method(globalThis, "fetch", async (_url: string, options: RequestInit) => {
    sent.push(options.body as FormData);
    return Response.json({ id: 42 }, { status: 201 });
  });
  await uploadCorrespondenceVersion("C1", 42, new File(["sample"], "draft.docx"), {
    idempotency_key: "edit-1", stage: "draft", summary: "Saved externally",
  });
  assert.equal(fetch.mock.calls[0].arguments[0], "https://example.test/cases/api/proceedings/C1/case-correspondence/42/upload-version");
  assert.equal(sent[0].get("stage"), "draft");
  assert.equal(sent[0].get("summary"), "Saved externally");
  assert.equal(sent[0].get("idempotency_key"), "edit-1");
  assert.equal((sent[0].get("file") as File).name, "draft.docx");
});
