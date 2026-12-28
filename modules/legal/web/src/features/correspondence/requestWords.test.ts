import assert from "node:assert/strict";
import test from "node:test";
import { askedLine, maybeMark, maybeTitle, requestGroups, requestMarks, requestsByRow, requestState, whoAsks } from "./requestWords.ts";

const row = (status: "open" | "partial" | "closed", deadline: string | null, origin_id = 1) =>
  ({ status, deadline, origin_id, status_label: { open: "Open", partial: "Partial response", closed: "Closed" }[status] });

test("a request past its deadline is overdue until it is closed", () => {
  assert.deepEqual(requestState(row("open", "2026-01-01"), "2026-01-02"), { tone: "bad", text: "Overdue" });
  assert.deepEqual(requestState(row("open", "2026-01-02"), "2026-01-02"), { tone: "warn", text: "Open" });
  assert.equal(requestState(row("partial", "2026-01-01"), "2026-01-02").text, "Overdue, answered in part");
  assert.deepEqual(requestState(row("closed", "2026-01-01"), "2026-01-02"), { tone: "ok", text: "Closed" });
  assert.equal(requestState(row("open", null), "2026-01-02").text, "Open");
});

const asked = (asked_by: "you" | "them" | "", origin_direction: string) => ({ asked_by, origin_direction, responsible_party: "Dana" });

test("an old request is yours only on something you sent; nobody guesses for one you received", () => {
  assert.equal(whoAsks(asked("", "outgoing")), "you");
  assert.equal(whoAsks(asked("", "incoming")), "");
  assert.equal(whoAsks(asked("you", "incoming")), "you", "a request of yours quoted in their letter");
  assert.equal(askedLine(asked("them", "incoming")), "Asked by them · Dana has to answer");
  assert.equal(askedLine(asked("", "incoming")), "Dana has to answer");
});

test("open requests are grouped by whose turn it is", () => {
  const rows = [asked("them", "incoming"), asked("", "outgoing"), asked("", "incoming"), asked("you", "outgoing")];
  assert.deepEqual(requestGroups(rows).map((g) => [g.title, g.rows.length]),
    [["Waiting for them", 2], ["Waiting for you", 1], ["Who asked is not set", 1]]);
  assert.deepEqual(requestGroups([]), []);
});

test("a row's marks: late first, then what is asked of you, then what you asked; closed ones say nothing", () => {
  const r = (who: "you" | "them" | "", status: "open" | "partial" | "closed" = "open", deadline: string | null = null, way = "incoming") =>
    ({ ...asked(who, way), status, deadline });
  const texts = (...rows: ReturnType<typeof r>[]) => requestMarks(rows, "2026-01-02").map((m) => m.text);
  assert.deepEqual(texts(r("you")), ["You asked for something"]);
  assert.deepEqual(texts(r("you"), r("them", "partial"), r("them", "open", "2026-01-01")),
    ["1 overdue", "Asks you for 2 things", "You asked for something"]);
  assert.deepEqual(texts(r("")), ["Open request"]);
  assert.deepEqual(texts(r("", "open", null, "outgoing"), r("you")), ["You asked for 2 things"]);
  assert.deepEqual(texts(r("them", "closed", "2020-01-01")), []);
});

test("an email's requests go by its label, a letter's by its key", () => {
  const got = requestsByRow([{ email_label: "COR-1", origin_id: 4 }, { email_label: "", origin_id: 5 }, { email_label: "COR-1", origin_id: 6 }]);
  assert.deepEqual([...got].map(([key, rows]) => [key, rows.length]), [["COR-1", 2], ["letter-5", 1]]);
});

test("a hint says may, and who seems to ask", () => {
  assert.equal(maybeMark.text, "May ask for something");
  assert.equal(maybeTitle("them"), "This may ask you for something");
  assert.equal(maybeTitle("you"), "You may have asked for something");
});
