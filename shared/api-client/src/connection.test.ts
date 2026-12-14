// Run: node --test shared/api-client/src/connection.test.ts  (Node 22 strips the types)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  connectionState,
  friendlyMessage,
  isTransient,
  onConnectionChange,
  RECONNECTING,
  reportDown,
  reportUp,
  SERVER_ERROR,
} from "./connection.ts";

test("a server crash never shows the server's raw text", () => {
  assert.equal(friendlyMessage(500, undefined, "Internal Server Error"), SERVER_ERROR);
  assert.equal(
    friendlyMessage(500, { code: "server_error", detail: SERVER_ERROR, reference: "E-20261209-abc123" }, ""),
    `${SERVER_ERROR} (reference E-20261209-abc123)`,
  );
  assert.equal(friendlyMessage(404, undefined, "<html>"), "Not found.");
  assert.equal(friendlyMessage(400, { detail: "Choose another document." }, "Bad Request"), "Choose another document.");
});

test("a restarting database or no answer reads as reconnecting and is retried", () => {
  assert.equal(friendlyMessage(503, { code: "database_unavailable" }, "Service Unavailable"), RECONNECTING);
  assert.equal(friendlyMessage(0, undefined, ""), RECONNECTING);
  assert.ok(isTransient(503) && isTransient(0) && isTransient(502));
  assert.ok(!isTransient(500) && !isTransient(404));
});

test("connection state tells its listeners once per change", () => {
  const seen: string[] = [];
  const stop = onConnectionChange((s) => seen.push(s));
  reportDown();
  reportDown();
  assert.equal(connectionState(), "down");
  reportUp();
  stop();
  reportDown();
  reportUp();
  assert.deepEqual(seen, ["down", "up"]);
});
