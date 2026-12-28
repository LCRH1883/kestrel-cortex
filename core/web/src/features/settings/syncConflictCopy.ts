/** Plain words for each sync conflict in Settings › Sync: what happened, to which record, and what each
 *  choice does. Only choices that can work are returned. Pure functions, tested with node --test (sync.test.ts). */
import type {
  ConflictChoice, ConflictKind, ConflictPlace, LinkedReview, MergeDetail, MergePicks, SyncConflict,
} from "./sync.ts";

export interface ConflictAction {
  choice: ConflictChoice;
  label: string;
  /** What happens when this is chosen. */
  effect: string;
  enabled: boolean;
  /** Why it cannot be chosen yet (shown as words, never only as a greyed-out button). */
  reason?: string;
}

export interface ConflictLink {
  label: string;
  href: string;
}

export interface ConflictCopy {
  kind: ConflictKind;
  title: string;
  explanation: string;
  actions: ConflictAction[];
  links: ConflictLink[];
  /** Pick each detail from either copy, when the record can be merged. */
  merge?: ConflictAction;
  /** The other ways out, and why each is not possible here. Shown under the buttons. */
  refused?: RefusedChoice[];
}

export interface RefusedChoice {
  /** One label, or several that share the reason ("Merge and Keep both"). */
  label: string;
  reason: string;
}

const OPTION_LABELS = {
  keep_server: "Keep server version", apply_desktop: "Use desktop version", merge: "Merge", keep_both: "Keep both",
} as const;

/** Every choice the server says is not possible and that has no button saying so already. */
function refusedChoices(c: SyncConflict, copy: ConflictCopy): RefusedChoice[] {
  const shown = new Set<string>([...copy.actions, ...(copy.merge ? [copy.merge] : [])].map((a) => a.choice));
  const pair = copy.kind === "duplicate_link"; // its two buttons already are "merge" and "keep both"
  const byReason = new Map<string, string[]>();
  for (const o of pair || copy.actions.length === 0 ? [] : c.choices ?? []) {
    if (o.allowed || shown.has(o.key)) continue;
    const label = o.key === "apply_desktop" && copy.kind === "deleted_on_desktop"
      ? "Delete as on the desktop" : OPTION_LABELS[o.key];
    byReason.set(o.reason, [...(byReason.get(o.reason) ?? []), label]);
  }
  return [...byReason].map(([reason, labels]) => ({ label: words(labels), reason }));
}

const HIDDEN = "The source is unavailable. Conflict details are hidden.";

function lower(name: string): string {
  return name ? name.charAt(0).toLowerCase() + name.slice(1) : "record";
}

function upper(text: string): string {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

function words(names: string[]): string {
  if (names.length <= 1) return names.join("");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

function fieldNames(c: Pick<SyncConflict, "changed_fields">): string {
  const fields = c.changed_fields.map((f) => f.replace(/_/g, " "));
  return fields.length ? words(fields) : "no visible fields";
}

/** Links to the evidence item (when known) or the case of a record. */
export function placeLinks(place: Partial<ConflictPlace>, what = "Open"): ConflictLink[] {
  if (!place.case_code) return [];
  const code = encodeURIComponent(place.case_code);
  if (place.evidence_label) {
    return [{ label: `${what} ${place.evidence_label}`, href: `/c/${code}/evidence/${encodeURIComponent(place.evidence_label)}` }];
  }
  return [{ label: `${what} case ${place.case_code}`, href: `/c/${code}` }];
}

function uniqueLinks(links: ConflictLink[]): ConflictLink[] {
  const seen = new Set<string>();
  return links.filter((link) => !seen.has(link.href) && seen.add(link.href));
}

function kindOf(c: SyncConflict, review?: LinkedReview): ConflictKind {
  if (review?.kind === "duplicate_link" || review?.kind === "waiting_link") return review.kind;
  if (review) return "linked_review";
  if (c.kind) return c.kind;
  if (c.op === "D") return "deleted_on_desktop";
  return Object.keys(c.server_fields || {}).length === 0 ? "deleted_on_server" : "edited_both";
}

function duplicateCopy(c: SyncConflict, review: LinkedReview): ConflictCopy {
  const where = review.evidence_label
    ? `${review.page ? `page ${review.page} of ` : ""}${review.evidence_label}`
    : "the same passage";
  const links: ConflictLink[] = [];
  if (review.case_code && review.evidence_label) links.push(...placeLinks(review, "Open"));
  if (review.case_code && review.target_path && review.target) {
    links.push({ label: `Open ${review.target}`, href: `/c/${encodeURIComponent(review.case_code)}/${review.target_path}` });
  }
  const problem = review.merge_problem ?? undefined;
  return {
    kind: "duplicate_link",
    title: review.label || "Two links to the same passage",
    explanation:
      `Two evidence links connect ${where} to ${review.target ?? "the same target"}. They were made separately, ` +
      "for example on two computers, so the app cannot tell whether they are one link or two. Compare them and choose.",
    actions: [
      {
        choice: "apply_desktop",
        label: "These are the same link",
        effect:
          "Merges them into one link. The older link is kept. Every argument, reasoning step and timeline entry that " +
          "cites either link will cite it. Both histories stay in the activity log.",
        enabled: !problem && !c.withheld,
        reason: problem,
      },
      {
        choice: "keep_server",
        label: "Keep both",
        effect: "Both links stay as they are. After the next sync every computer keeps both, and this pair is not shown again.",
        enabled: !c.withheld,
      },
    ],
    links: uniqueLinks(links),
  };
}

function waitingCopy(review: LinkedReview): ConflictCopy {
  const where = review.evidence_label
    ? `${review.page ? `page ${review.page} of ` : ""}${review.evidence_label}`
    : "the same passage";
  const links: ConflictLink[] = review.case_code && review.evidence_label ? placeLinks(review, "Open") : [];
  if (review.case_code && review.target_path && review.target) {
    links.push({ label: `Open ${review.target}`, href: `/c/${encodeURIComponent(review.case_code)}/${review.target_path}` });
  }
  return {
    kind: "waiting_link",
    title: "Two links to the same passage are waiting for a decision on the server",
    explanation:
      `The server has two separately made links from ${where} to ${review.target ?? "the same target"}. This ` +
      "computer already has one of them, so it keeps the other aside until someone on the server chooses " +
      "“These are the same link” or “Keep both”. The rest of the sync carries on. Nothing needs to be done here.",
    actions: [],
    links: uniqueLinks(links),
  };
}

/** The words and the choices for one conflict, with the reason for each choice that is not possible. */
export function conflictCopy(c: SyncConflict, review?: LinkedReview): ConflictCopy {
  const copy = wordsFor(c, review);
  return { ...copy, refused: refusedChoices(c, copy) };
}

function wordsFor(c: SyncConflict, review?: LinkedReview): ConflictCopy {
  const kind = kindOf(c, review);
  const record = lower(c.model_name);
  const Record = upper(c.model_name || "Record");
  const who = c.device || "a desktop";
  const pending = c.status === "pending";
  const keepAllowed = pending && c.can_keep_server !== false;
  const applyAllowed = pending && c.can_apply_desktop !== false && !c.withheld && !c.protected_review;

  if (review && kind === "duplicate_link") return duplicateCopy(c, review);
  if (review && kind === "waiting_link") return waitingCopy(review);
  if (review) {
    return {
      kind,
      title: review.label,
      explanation: "Two computers accepted this evidence link with different decisions. Choose which decision to keep.",
      actions: [
        { choice: "keep_server", label: "Keep server decision", enabled: pending,
          effect: "The server keeps its decision and closes the conflicts for all linked records." },
        { choice: "apply_desktop", label: "Use desktop decision", enabled: pending,
          effect: "The desktop decision replaces the server decision and updates the linked records together." },
      ],
      links: [],
    };
  }
  if (kind === "linked_review" || kind === "duplicate_link" || kind === "waiting_link") {
    const title = kind === "linked_review" ? "Evidence link review" : "Two links to the same passage";
    return {
      kind,
      title,
      explanation: c.withheld ? HIDDEN : "The linked review is unavailable. Refresh this page to review it again.",
      actions: [],
      links: [],
    };
  }
  if (kind === "waiting_parent") {
    // Held by this computer, not a disagreement: no choice to make, it finishes by itself.
    const parent = c.waiting_for ? `its ${c.waiting_for}` : "the record it belongs to";
    return {
      kind,
      title: `${Record} is waiting for ${parent}`,
      explanation: `Waiting for ${parent} from the server. It is added automatically when that arrives. ` +
        "If it stays here after several syncs, the server may be keeping that record back from this computer.",
      actions: [],
      links: c.withheld ? [] : placeLinks(c, "Open"),
    };
  }
  if (c.withheld) {
    return {
      kind,
      title: Record,
      explanation: HIDDEN,
      actions: [{ choice: "keep_server", label: "Keep server version", enabled: keepAllowed && kind !== "deferred_delete",
        effect: "Nothing on the server changes." }],
      links: [],
    };
  }

  const place = placeLinks(c);
  if (kind === "deferred_delete") {
    const blocking = c.blocking ?? [];
    const names = [...new Set(blocking.map((b) => lower(b.record)))];
    const explanation = blocking.length
      ? `The server deleted this ${record}. This computer has work that has not been sent yet and still uses it ` +
        `(${words(names)}). The delete waits so that work is not lost. Remove or change that work first; the delete ` +
        "then finishes by itself on the next sync, or when you keep the server version."
      : `The server deleted this ${record}. The work on this computer that used it is gone, so the delete can finish.`;
    return {
      kind,
      title: `${Record} was deleted on the server`,
      explanation,
      actions: [{
        choice: "keep_server",
        label: "Keep server version",
        effect: `Deletes this ${record} from this computer too, as on the server.`,
        enabled: keepAllowed,
        reason: keepAllowed ? undefined : "First remove or change the work that still uses it.",
      }],
      links: uniqueLinks([...blocking.flatMap((b) => placeLinks(b, "Open")), ...place]),
    };
  }
  if (kind === "missing_target") {
    const targets = c.targets ?? [];
    const missing = targets.filter((t) => t.state !== "present");
    const parts = missing.map((t) =>
      t.state === "held"
        ? `the ${lower(t.record)} it belongs to is waiting in another conflict`
        : t.state === "deleted"
          ? `the ${lower(t.record)} it belongs to was deleted on the server`
          : `the ${lower(t.record)} it belongs to is not on the server`);
    const explanation = missing.length
      ? `${upper(who)} sent a ${record} that the server could not save: ${words(parts)}.`
      : `${upper(who)} sent a ${record} that the server could not save at the time. What it refers to is back on the server.`;
    const actions: ConflictAction[] = [{
      choice: "keep_server",
      label: "Discard the desktop's change",
      effect: `The server keeps its version. The ${record} stays only on ${who} until someone there removes or changes it.`,
      enabled: keepAllowed,
    }];
    if (applyAllowed) {
      actions.push({ choice: "apply_desktop", label: "Use desktop version", enabled: true,
        effect: `Saves the desktop's ${record} on the server. Every computer receives it on its next sync.` });
    }
    const held = missing.filter((t) => t.conflict_id !== null)
      .map((t) => ({ label: `Go to the conflict for the ${lower(t.record)}`, href: `#sync-conflict-${t.conflict_id}` }));
    return { kind, title: `${Record} from ${who} refers to something the server no longer has`, explanation, actions,
      links: uniqueLinks([...held, ...place]) };
  }

  const protectedReason = c.protected_review
    ? "The server kept a completed review. Change it in its original workspace, with its linked records."
    : undefined;
  const reviewNote = c.protected_review
    ? " The server kept a completed review. Check the decision and its linked records together in their original workspace."
    : "";
  const apply = (label: string, effect: string): ConflictAction[] =>
    pending && c.can_apply_desktop !== false && !c.withheld
      ? [{ choice: "apply_desktop", label, effect, enabled: applyAllowed, reason: protectedReason }]
      : [];
  if (kind === "deleted_on_server") {
    return {
      kind,
      title: `${Record} was deleted on the server`,
      explanation: `${upper(who)} changed it after the server deleted it: ${fieldNames(c)}.${reviewNote}`,
      actions: [
        { choice: "keep_server", label: "Keep server version", enabled: keepAllowed,
          effect: `The ${record} stays deleted. ${upper(who)} removes it on its next sync.` },
        ...apply("Use desktop version", `Restores the ${record} on the server with the desktop's changes.`),
      ],
      links: place,
    };
  }
  if (kind === "deleted_on_desktop" && c.server_gone) {
    return {
      kind,
      title: `${Record} was deleted on ${who} and on the server`,
      explanation: "Both copies deleted it since, so nothing is left to choose.",
      actions: [{ choice: "keep_server", label: "Close", enabled: keepAllowed, effect: "Nothing changes." }],
      links: place,
    };
  }
  if (kind === "deleted_on_desktop") {
    return {
      kind,
      title: `${Record} was deleted on ${who}`,
      explanation: `It was also changed on the server after that computer last synced, so the server kept it.${reviewNote}`,
      actions: [
        { choice: "keep_server", label: "Keep server version", enabled: keepAllowed,
          effect: `The ${record} stays. ${upper(who)} receives it again on its next sync.` },
        ...apply("Delete as on the desktop", `Deletes the ${record} on the server and on every computer.`),
      ],
      links: place,
    };
  }
  const possible = new Set((pending ? c.choices ?? [] : []).filter((o) => o.allowed).map((o) => o.key));
  const merge = possible.has("merge") && (c.merge_details ?? []).length > 1;
  const both: ConflictAction[] = possible.has("keep_both") ? [{ choice: "keep_both", label: "Keep both", enabled: true,
    effect: `The server's ${record} stays, and the version from ${who} becomes a second ${record}.` }] : [];
  return {
    kind,
    title: `${Record} was changed in two places`,
    explanation: merge
      ? `Changed on ${who} and on the server since that computer last synced. Pick each detail, or keep one copy whole.${reviewNote}`
      : `Changed on ${who} and on the server since that computer last synced: ${fieldNames(c)}.${reviewNote}`,
    actions: [
      { choice: "keep_server", label: merge ? "Keep all from the server" : "Keep server version", enabled: keepAllowed,
        effect: `The server's values stay. ${upper(who)} receives them on its next sync.` },
      ...apply(merge ? `Keep all from ${who}` : "Use desktop version", "The desktop's values replace the server's on every computer."),
      ...both,
    ],
    merge: merge ? { choice: "merge", label: `Save merged ${record}`, enabled: true,
      effect: "The picked details become one record on every computer." } : undefined,
    links: place,
  };
}

/** What still has to be picked before a merge can be saved; "" when every detail has a version. */
export function mergeLeft(details: MergeDetail[], picks: MergePicks): string {
  const left = details.filter((d) => !picks[d.key]);
  return left.length ? `Still to pick: ${words(left.map((d) => lower(d.label)))}.` : "";
}
