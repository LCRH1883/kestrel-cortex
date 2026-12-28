import {
  CopyOutlined,
  DeleteOutlined,
  ExportOutlined,
  FileSearchOutlined,
  LinkOutlined,
  LockOutlined,
  PlusOutlined,
  PrinterOutlined,
  SearchOutlined,
} from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { binderLocationUrl, readerUrl } from "@caseorg/ui/links/urls";
import { absoluteUrl, openInNewTab, useCopy } from "../authorities/authorityMenus";
import { location } from "./binderParts";
import type { BinderRow, Candidate, EditionDetail, EditionSummary, IndexRow } from "./types";
import { NEW_PLACE, OPEN_NEW } from "@caseorg/core-web/features/settings/newWindow";

/** Frozen editions never change: every edit is shown disabled with this reason. */
const FROZEN = "Frozen edition";

/** What the desk does when a menu item is chosen (selection, tabs and the URL live in BinderDesk). */
export interface BinderDeskActions {
  showEdition: (editionId: number) => void;
  editionTab: (editionId: number) => void;
  addTab: (editionId: number) => void;
  exportPack: (editionId: number) => void;
  selectLeaf: (leafId: number) => void;
  findElsewhere: (q: string) => void;
  showCandidate: (c: Candidate) => void;
}

/** Context menus of the binder tree (binders, editions), the leaf map and lookup results. */
export function useBinderMenus(code: string, a: BinderDeskActions) {
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const copy = useCopy();
  const refresh = (editionId: number) => {
    qc.invalidateQueries({ queryKey: ["binder-edition", code, editionId] });
    qc.invalidateQueries({ queryKey: ["binders", code] });
    qc.invalidateQueries({ queryKey: ["binder-resolve", code] });
  };
  const onError = (e: Error) => message.error(e.message);

  const freeze = useMutation({
    mutationFn: (editionId: number) => api(`proceedings/${code}/binder-editions/${editionId}/freeze`, { method: "POST" }),
    onSuccess: (_, editionId) => {
      message.success("Edition frozen. Its map can no longer change.");
      refresh(editionId);
    },
    onError,
  });
  const newEdition = useMutation({
    mutationFn: ({ binderId, copyFrom }: { binderId: number; copyFrom?: number }) =>
      api<EditionSummary>(`proceedings/${code}/binders/${binderId}/editions`, {
        method: "POST",
        body: JSON.stringify({ copy_from: copyFrom ?? null }),
      }),
    onSuccess: (ed) => {
      qc.invalidateQueries({ queryKey: ["binders", code] });
      message.success(`Edition ${ed.number} created as a draft.`);
      a.showEdition(ed.id);
    },
    onError,
  });
  const removeLeaf = useMutation({
    mutationFn: ({ editionId, leafId }: { editionId: number; leafId: number }) =>
      api(`proceedings/${code}/binder-editions/${editionId}/leaves/${leafId}`, { method: "DELETE" }),
    onSuccess: (_, v) => refresh(v.editionId),
    onError,
  });

  const binder = (b: BinderRow): ContextMenuItem[] => {
    const latest = b.editions.at(-1);
    return [
      { key: "new", label: "New edition", icon: <PlusOutlined />, onSelect: () => newEdition.mutate({ binderId: b.id }) },
      ...(latest && latest.leaf_count > 0
        ? [
            {
              key: "copy",
              label: `Copy edition ${latest.number}`,
              icon: <CopyOutlined />,
              onSelect: () => newEdition.mutate({ binderId: b.id, copyFrom: latest.id }),
            },
          ]
        : []),
      { type: "divider" },
      { key: "title", label: "Copy binder title", icon: <CopyOutlined />, onSelect: () => copy(b.title, "Title") },
    ];
  };

  const edition = (e: EditionSummary, b: BinderRow): ContextMenuItem[] => {
    const link = `/c/${code}/binders?edition=${e.id}`;
    return [
      { key: "open", label: "Show leaf map", onSelect: () => a.showEdition(e.id) },
      { key: "details", label: "Edition details", onSelect: () => a.editionTab(e.id) },
      { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(link) },
      { type: "divider" },
      { key: "map", label: "Map leaves…", icon: <PlusOutlined />, disabled: e.frozen, reason: FROZEN, onSelect: () => a.addTab(e.id) },
      {
        key: "freeze",
        label: "Freeze edition…",
        icon: <LockOutlined />,
        disabled: e.frozen || e.leaf_count === 0,
        reason: e.frozen ? FROZEN : "An edition with no leaves can't be frozen",
        onSelect: () =>
          modal.confirm({
            title: `Freeze edition ${e.number}?`,
            content: "A frozen edition can't be edited. To change the map later, create a new edition.",
            okText: "Freeze",
            onOk: () => freeze.mutateAsync(e.id),
          }),
      },
      { type: "divider" },
      {
        key: "print",
        label: "Print index",
        icon: <PrinterOutlined />,
        onSelect: () => window.open(`/c/${code}/binders?print=${e.id}`, "_blank", "noopener"),
      },
      {
        key: "export",
        label: "Export hearing pack…",
        icon: <ExportOutlined />,
        disabled: !e.frozen,
        reason: "Freeze this edition before exporting a disconnected hearing pack.",
        onSelect: () => a.exportPack(e.id),
      },
      { type: "divider" },
      {
        key: "name",
        label: "Copy name",
        icon: <CopyOutlined />,
        onSelect: () => copy(`${b.title}, edition ${e.number}`, "Name"),
      },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(absoluteUrl(link), "Link") },
    ];
  };

  /** A leaf as it is called on screen and in court: "Brief, edition 2, Vol 1 · Tab 3 · leaf 14". */
  const where = (title: string, number: number, r: { volume: number; tab: string; leaf: number }) =>
    `${title}, edition ${number}, ${location(r)}`;
  const locLink = (number: number, r: { volume: number; tab: string; leaf: number }) =>
    absoluteUrl(binderLocationUrl(code, { edition: number, volume: r.volume, tab: r.tab, leaf: r.leaf }));

  const leaf = (ed: EditionDetail, r: IndexRow): ContextMenuItem[] => {
    const label = r.evidence_label;
    const page = label ? readerUrl(code, label, r.version, r.source_page) : null;
    return [
      { key: "details", label: "Show details", onSelect: () => a.selectLeaf(r.leaf_id) },
      ...(page
        ? [
            { key: "open", label: "Open page", icon: <FileSearchOutlined />, onSelect: () => navigate(page) },
            { key: "tab", label: `Open page in new ${NEW_PLACE}`, icon: <ExportOutlined />, onSelect: () => openInNewTab(page) },
          ]
        : []),
      ...(label && r.source_page != null
        ? [
            {
              key: "find",
              label: "Find this page in other binders",
              icon: <SearchOutlined />,
              onSelect: () => a.findElsewhere(`${label} p ${r.source_page}`),
            },
          ]
        : []),
      { type: "divider" },
      { key: "loc", label: "Copy location", icon: <CopyOutlined />, onSelect: () => copy(where(ed.binder.title, ed.number, r), "Location") },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(locLink(ed.number, r), "Link") },
      { type: "divider" },
      {
        key: "remove",
        label: "Remove leaf…",
        icon: <DeleteOutlined />,
        danger: !ed.frozen,
        disabled: ed.frozen,
        reason: FROZEN,
        onSelect: () =>
          modal.confirm({
            title: `Remove leaf ${r.leaf}?`,
            okText: "Remove",
            okButtonProps: { danger: true },
            onOk: () => removeLeaf.mutateAsync({ editionId: ed.id, leafId: r.leaf_id }),
          }),
      },
    ];
  };

  const candidate = (c: Candidate): ContextMenuItem[] => {
    const label = c.label;
    const page = label ? readerUrl(code, label, c.version, c.source_page) : null;
    return [
      { key: "map", label: "Show in leaf map", onSelect: () => a.showCandidate(c) },
      ...(page
        ? [
            { key: "open", label: "Open page", icon: <FileSearchOutlined />, onSelect: () => navigate(page) },
            { key: "tab", label: `Open page in new ${NEW_PLACE}`, icon: <ExportOutlined />, onSelect: () => openInNewTab(page) },
          ]
        : []),
      { type: "divider" },
      { key: "loc", label: "Copy location", icon: <CopyOutlined />, onSelect: () => copy(where(c.binder, c.edition, c), "Location") },
      { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(locLink(c.edition, c), "Link") },
    ];
  };

  /** A binder with no edition yet (for example one created outside the desk): build its edition 1. */
  const buildFirstEdition = (binderId: number) => newEdition.mutate({ binderId });
  const building = newEdition.isPending ? newEdition.variables?.binderId ?? null : null;

  return { binder, edition, leaf, candidate, buildFirstEdition, building };
}
