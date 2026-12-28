import assert from "node:assert/strict";
import { test } from "node:test";
import { fixCommand, serviceMeaning, serviceName, serviceState, shortDetail } from "./healthWords.ts";

test("a check is working, needs attention, or was not looked at", () => {
  assert.equal(serviceState({ ok: true, detail: "" }), "working");
  assert.equal(serviceState({ ok: false, detail: "" }), "attention");
  assert.equal(serviceState({ ok: true, status: "not_checked", detail: "" }), "not_checked");
});

test("known services say what their state means; unknown ones still have a name", () => {
  assert.equal(serviceMeaning("worker", { ok: false, detail: "" }), "New files wait and are not read");
  assert.equal(serviceName("new_thing"), "new thing");
  assert.equal(serviceMeaning("new_thing", { ok: false, detail: "" }), "Read the details");
});

test("a command is taken from the message only when the message names one", () => {
  assert.equal(fixCommand("No worker is running. Start it with: docker compose up worker"), "docker compose up worker");
  assert.equal(fixCommand("Not installed"), null);
});

test("the grey line keeps the first part of a long message", () => {
  assert.equal(shortDetail("tesseract 5.5.4 (/opt/bin/tesseract); languages: eng"), "tesseract 5.5.4");
  assert.equal(shortDetail("No worker is running. Start it with: x"), "No worker is running");
  assert.equal(shortDetail("PostgreSQL 17.8"), "PostgreSQL 17.8");
});
