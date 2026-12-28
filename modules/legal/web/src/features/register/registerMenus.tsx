import {
  BranchesOutlined,
  CalendarOutlined,
  CheckOutlined,
  DeleteOutlined,
  EditOutlined,
  SafetyCertificateOutlined,
  SwapOutlined,
  UploadOutlined,
  CheckSquareOutlined,
  ClockCircleOutlined,
  DesktopOutlined,
  DiffOutlined,
  EyeOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  FilterOutlined,
  HistoryOutlined,
  LinkOutlined,
  MailOutlined,
  PlusOutlined,
  UndoOutlined,
} from "@caseorg/ui/icons";
import { fileUrl } from "@caseorg/api-client/api";
import { openInDefaultApp } from "@caseorg/core-web/features/settings/desktopBridge";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { claimUrl, correspondenceUrl, documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { copyItem, copyLinkItem, newTabItem, tidy, type MenuKit } from "../claims/menuKit";
import type { ThreadLine } from "./DocumentThread";
import type {
  CompareParagraphSummary,
  ParagraphMappingKind,
  ProceduralEventRow,
  RegisterDraft,
  RegisterItem,
  RegisterParagraphRow,
  RegisterVersion,
  ReviewQueueItem,
  ReviewQueueStatus,
} from "./types";

type Go = (path: string) => void;
const divider = (key: string): ContextMenuItem => ({ type: "divider", key });

/** The actions of the register screen for one document (each selects the document first when needed). */
export interface RegisterRowActions {
  select: (familyId: number) => void;
  showSource: (familyId: number) => void;
  addAmended: (familyId: number) => void;
  rename: (familyId: number) => void;
  compare: (familyId: number) => void;
  recordEvent: (familyId: number) => void;
  worksheet: (familyId: number) => void;
  markAsEvidence: (label: string, version?: number | null) => void;
  /** A one-version document filed as its own entry: move it in as the newest version of another. */
  moveInto: (familyId: number) => void;
  deleteDocument: (r: RegisterItem) => void;
}

/** A document row of the case document register. */
export function registerRowMenu(kit: MenuKit, code: string, go: Go, r: RegisterItem, a: RegisterRowActions): ContextMenuItem[] {
  const ev = r.current_version?.evidence;
  const isPleading = r.doc_type.is_pleading || r.home_class === 1;
  return tidy([
    { key: "open", label: "Open", icon: <EyeOutlined />, onSelect: () => a.select(r.id) },
    newTabItem(kit, documentsUrl(code, r.id)),
    !!ev?.label && { key: "source", label: "Show file", icon: <FileTextOutlined />, onSelect: () => a.showSource(r.id) },
    !!ev?.label && {
      key: "open-default-app",
      label: "Open in default app",
      icon: <DesktopOutlined />,
      onSelect: () => {
        const filename = ev.original_name || `${r.display_label || ev.label}.pdf`;
        void openInDefaultApp({
          url: fileUrl(code, ev.label!, ev.version ?? 1),
          filename,
          editable: false,
        })
          .then(() => kit.message.success(`Opened ${filename} in default app (read-only copy)`))
          .catch((err: unknown) =>
            kit.message.error(err instanceof Error ? err.message : "Could not open file in default app"),
          );
      },
    },
    !!ev?.label && {
      key: "reader",
      label: "Open in full reader",
      icon: <FileSearchOutlined />,
      onSelect: () => go(readerUrl(code, ev.label!, ev.version, 1)),
    },
    divider("d-edit"),
    { key: "amend", label: "Add amended version…", icon: <PlusOutlined />, onSelect: () => a.addAmended(r.id) },
    { key: "rename", label: "Rename…", icon: <EditOutlined />, onSelect: () => a.rename(r.id) },
    r.version_count === 1 && {
      key: "move-into",
      label: "Make it a version of another document…",
      icon: <SwapOutlined />,
      onSelect: () => a.moveInto(r.id),
    },
    !!ev?.label && {
      key: "evidence",
      label: "Mark as evidence",
      icon: <SafetyCertificateOutlined />,
      onSelect: () => a.markAsEvidence(ev.label!, ev.version),
    },
    divider("d-tools"),
    r.version_count >= 2 && { key: "compare", label: "Compare versions…", icon: <DiffOutlined />, onSelect: () => a.compare(r.id) },
    { key: "event", label: "Record event / service…", icon: <CalendarOutlined />, onSelect: () => a.recordEvent(r.id) },
    isPleading &&
      r.current_version && {
        key: "worksheet",
        label: "Paragraphs and answers",
        icon: <FileTextOutlined />,
        onSelect: () => a.worksheet(r.id),
      },
    r.related_family && {
      key: "related",
      label: `Open related: ${r.related_family.display_label}`,
      icon: <LinkOutlined />,
      onSelect: () => go(documentsUrl(code, r.related_family!.id)),
    },
    divider("d-copy"),
    copyItem(kit, "copy-title", "Copy title", r.display_label),
    !!ev?.label && copyItem(kit, "copy-ev", `Copy ${ev.label}`, ev.label),
    copyLinkItem(kit, documentsUrl(code, r.id)),
    divider("d-delete"),
    { key: "delete", label: "Delete document…", icon: <DeleteOutlined />, danger: true, onSelect: () => a.deleteDocument(r) },
  ]);
}

/** What a line of a document's thread can do. */
export interface ThreadActions {
  view: (line: ThreadLine) => void;
  openFile: (label: string, version: number | null) => void;
  editVersion: (v: RegisterVersion) => void;
  makeCurrent: (v: RegisterVersion) => void;
  addFile: (v: RegisterVersion) => void;
  addDraft: (besideVersionId: number | null) => void;
  makeVersion: (d: RegisterDraft) => void;
  moveVersion: (v: RegisterVersion) => void;
  recordService: (v: RegisterVersion) => void;
  replaceFile: (label: string) => void;
  markAsEvidence: (label: string, version?: number | null) => void;
  deleteLine: (line: ThreadLine) => void;
}

/** A version, file or draft in a document's thread. */
export function threadLineMenu(kit: MenuKit, line: ThreadLine, a: ThreadActions): ContextMenuItem[] {
  const file =
    line.kind === "version" ? line.version.evidence : line.kind === "file" ? line.file.file : line.draft.file;
  const label = file?.label ?? null;
  const version = file?.version ?? null;
  return tidy([
    !!label && { key: "view", label: "Show file", icon: <EyeOutlined />, onSelect: () => a.view(line) },
    !!label && { key: "reader", label: "Open in full reader", icon: <FileSearchOutlined />, onSelect: () => a.openFile(label, version) },
    divider("d-edit"),
    line.kind === "version" && { key: "edit", label: "Rename / edit details…", icon: <EditOutlined />, onSelect: () => a.editVersion(line.version) },
    line.kind === "version" && !line.version.is_current && {
      key: "current", label: "Make current", icon: <CheckOutlined />, onSelect: () => a.makeCurrent(line.version),
    },
    line.kind === "version" && { key: "add-file", label: "Add a file (stamped copy, Word source…)", icon: <UploadOutlined />, onSelect: () => a.addFile(line.version) },
    line.kind === "version" && { key: "add-draft", label: "Add a draft beside it…", icon: <PlusOutlined />, onSelect: () => a.addDraft(line.version.id) },
    line.kind === "version" && { key: "service", label: "Record service…", icon: <CalendarOutlined />, onSelect: () => a.recordService(line.version) },
    line.kind === "version" && { key: "move", label: "Move to another document…", icon: <SwapOutlined />, onSelect: () => a.moveVersion(line.version) },
    line.kind === "draft" && { key: "make", label: "Make it a version…", icon: <BranchesOutlined />, onSelect: () => a.makeVersion(line.draft) },
    line.kind !== "version" && !!label && { key: "replace", label: "Replace file…", icon: <UploadOutlined />, onSelect: () => a.replaceFile(label) },
    !!label && {
      key: "evidence", label: "Mark as evidence", icon: <SafetyCertificateOutlined />, onSelect: () => a.markAsEvidence(label, version),
    },
    divider("d-copy"),
    !!label && copyItem(kit, "copy-label", `Copy ${label}`, label),
    divider("d-delete"),
    {
      key: "delete",
      label: line.kind === "version" ? "Delete version…" : line.kind === "draft" ? "Delete draft…" : "Delete file…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () => a.deleteLine(line),
    },
  ]);
}

/** What the court timeline can narrow to, from one event. */
export interface CourtEventActions {
  select: (eventId: number) => void;
  filterKind: (kind: string) => void;
  filterParty: (partyId: number) => void;
  filterClaim: (localId: string) => void;
  record: () => void;
  /** Event kinds the timeline has a filter for. */
  kinds: string[];
}

/** A row of the court process timeline. */
export function courtEventMenu(kit: MenuKit, code: string, go: Go, e: ProceduralEventRow, a: CourtEventActions): ContextMenuItem[] {
  const text = [e.event_date ?? "Undated", e.event_kind_label, e.title, e.family_label].filter(Boolean).join(" · ");
  return tidy([
    { key: "open", label: "Show details", icon: <EyeOutlined />, onSelect: () => a.select(e.id) },
    divider("d-open"),
    !!e.family_id && {
      key: "doc",
      label: `Open document: ${e.family_label ?? `#${e.family_id}`}`,
      icon: <FileTextOutlined />,
      onSelect: () => go(documentsUrl(code, e.family_id)),
    },
    !!e.family_id && newTabItem(kit, documentsUrl(code, e.family_id), "doc-tab"),
    !!e.evidence?.label && {
      key: "source",
      label: `Open source file (${e.evidence.label})`,
      icon: <FileSearchOutlined />,
      onSelect: () => go(readerUrl(code, e.evidence!.label, e.evidence!.version, 1)),
    },
    e.source_correspondence && {
      key: "corr",
      label: `Open correspondence (${e.source_correspondence.label})`,
      icon: <MailOutlined />,
      onSelect: () => go(correspondenceUrl(code, e.source_correspondence!.label)),
    },
    e.claim && {
      key: "claim",
      label: `Open allegation ${e.claim.local_id}`,
      onSelect: () => go(claimUrl(code, e.claim!.local_id)),
    },
    divider("d-filter"),
    a.kinds.includes(e.event_kind) && {
      key: "f-kind",
      label: `Show only: ${e.event_kind_label}`,
      icon: <FilterOutlined />,
      onSelect: () => a.filterKind(e.event_kind),
    },
    e.actor_id != null &&
      !!e.actor_label && {
        key: "f-party",
        label: `Show only: ${e.actor_label}`,
        icon: <FilterOutlined />,
        onSelect: () => a.filterParty(e.actor_id!),
      },
    e.claim && {
      key: "f-claim",
      label: `Show only: ${e.claim.local_id}`,
      icon: <FilterOutlined />,
      onSelect: () => a.filterClaim(e.claim!.local_id),
    },
    divider("d-record"),
    { key: "record", label: "Record court event…", icon: <PlusOutlined />, onSelect: a.record },
    divider("d-copy"),
    copyItem(kit, "copy", "Copy event", text),
  ]);
}

/** A review queue item: the same resolutions as its buttons. */
/** Relink is offered only while something is still on the earlier paragraph. */
export const canRelink = (item: ReviewQueueItem) =>
  !!item.left_behind &&
  item.left_behind.claims.length + item.left_behind.facts.length + item.left_behind.responses.length > 0;

export function reviewItemMenu(
  kit: MenuKit,
  item: ReviewQueueItem,
  a: { openFamily: (familyId: number) => void; resolve: (status: ReviewQueueStatus) => void; relink: () => void; busy: boolean },
): ContextMenuItem[] {
  const busy = a.busy ? { disabled: true, reason: "Saving…" } : {};
  const open = item.status === "open";
  return tidy([
    !!item.family_id && {
      key: "doc",
      label: `Open document: ${item.family_label || `#${item.family_id}`}`,
      icon: <FileTextOutlined />,
      onSelect: () => a.openFamily(item.family_id!),
    },
    divider("d-res"),
    open && { key: "confirm", label: "Confirm", icon: <CheckOutlined />, ...busy, onSelect: () => a.resolve("confirmed") },
    open &&
      canRelink(item) && { key: "relink", label: "Relink…", icon: <LinkOutlined />, ...busy, onSelect: a.relink },
    open && {
      key: "history",
      label: "Keep for history",
      icon: <HistoryOutlined />,
      ...busy,
      onSelect: () => a.resolve("retained_historical"),
    },
    open && { key: "defer", label: "Defer", icon: <ClockCircleOutlined />, ...busy, onSelect: () => a.resolve("deferred") },
    !open && { key: "reopen", label: "Reopen", icon: <UndoOutlined />, ...busy, onSelect: () => a.resolve("open") },
    divider("d-copy"),
    copyItem(kit, "copy", "Copy title", item.title),
  ]);
}

/** A paragraph of the pleading worksheet. */
export interface ParagraphActions {
  usable: boolean;
  wording: string;
  showPage: (page: number) => void;
  /** Tick only this paragraph and open the Claims tab, or the Answer tab. */
  linkClaim: () => void;
  recordResponse: () => void;
}

/** The parts of a paragraph's menu that are about the case: `work` leads the menu, `more` goes under More. */
export interface ParagraphMenuParts {
  work: ContextMenuItem[];
  more: ContextMenuItem[];
  copy: ContextMenuItem[];
}

export function paragraphMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  docLabel: string,
  p: RegisterParagraphRow,
  a: ParagraphActions,
): ParagraphMenuParts {
  const citation = [docLabel, p.part, `¶ ${p.label}`].filter(Boolean).join(" ");
  const claims: ContextMenuItem[] = p.claims.map((c) => ({
    key: `claim-${c.id}`,
    label: `${c.local_id} · ${c.title}`,
    onSelect: () => go(claimUrl(code, c.local_id)),
  }));
  return {
    work: tidy([
      a.usable && { key: "response", label: "Record an answer…", icon: <CheckSquareOutlined />, onSelect: a.recordResponse },
      a.usable && { key: "claim", label: "Link to a claim…", icon: <LinkOutlined />, onSelect: a.linkClaim },
      claims.length === 1 && { ...claims[0], key: "open-claim", label: `Open claim ${p.claims[0].local_id}` },
      claims.length > 1 && { key: "open-claims", label: "Open claim", children: claims },
    ]),
    more: tidy([
      p.page != null && { key: "show-page", label: `Show page ${p.page}`, icon: <FileSearchOutlined />, onSelect: () => a.showPage(p.page!) },
    ]),
    copy: [
      copyItem(kit, "copy-text", "Copy text", a.wording),
      copyItem(kit, "copy-cite", "Copy citation", citation),
    ],
  };
}

/** A mapping row of the amendment comparison. */
export function compareRowMenu(
  kit: MenuKit,
  code: string,
  go: Go,
  row: {
    kind: ParagraphMappingKind;
    carry_links: boolean;
    old_paragraph: CompareParagraphSummary | null;
    new_paragraph: CompareParagraphSummary | null;
  },
  kinds: { value: ParagraphMappingKind; label: string }[],
  a: { setKind: (k: ParagraphMappingKind) => void; setCarry: (on: boolean) => void },
): ContextMenuItem[] {
  const oldP = row.old_paragraph;
  const newP = row.new_paragraph;
  const links = (oldP?.claim_links ?? []).filter((c) => c.local_id || c.claim_local_id);
  return tidy([
    {
      key: "kind",
      label: "This paragraph is",
      children: kinds.map((k) => ({
        key: `kind-${k.value}`,
        label: k.label,
        icon: k.value === row.kind ? <CheckOutlined /> : undefined,
        disabled: k.value === row.kind,
        onSelect: () => a.setKind(k.value),
      })),
    },
    {
      key: "carry",
      label: row.carry_links ? "Leave its claims and answers with the earlier version" : "Carry over all its claims and answers",
      onSelect: () => a.setCarry(!row.carry_links),
    },
    divider("d-claims"),
    ...links.map((c) => {
      const id = (c.local_id || c.claim_local_id)!;
      return { key: `claim-${c.id}`, label: `Open claim ${id}`, onSelect: () => go(claimUrl(code, id)) };
    }),
    divider("d-copy"),
    oldP && copyItem(kit, "copy-old", "Copy earlier wording", oldP.text),
    newP && copyItem(kit, "copy-new", "Copy new wording", newP.text),
  ]);
}
