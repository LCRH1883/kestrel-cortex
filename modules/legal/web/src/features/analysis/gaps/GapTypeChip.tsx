import {
  BookOutlined, CalendarOutlined, ClaimsIcon, CopyOutlined, DisconnectOutlined, ExclamationCircleOutlined, FileAddOutlined,
  FileOutlined, QuestionCircleOutlined, ReadOutlined,
} from "@caseorg/ui/icons";
import type { ReactNode } from "react";
import type { GapType } from "../insights/types";
import { GAP_SHORT } from "./gapWords";

const ICON: Record<GapType, ReactNode> = {
  unsupported_premise: <DisconnectOutlined aria-hidden />,
  contested_premise: <ExclamationCircleOutlined aria-hidden />,
  unsupported_element: <DisconnectOutlined aria-hidden />,
  missing_authority: <ClaimsIcon aria-hidden />,
  unverified_authority: <ReadOutlined aria-hidden />,
  unknown_date: <CalendarOutlined aria-hidden />,
  unprocessed_document: <FileOutlined aria-hidden />,
  provenance: <CopyOutlined aria-hidden />,
  missing_binder: <BookOutlined aria-hidden />,
  missing_document: <FileAddOutlined aria-hidden />,
  other: <QuestionCircleOutlined aria-hidden />,
};

/** What kind of gap it is: an icon and two or three words, the full wording on hover. */
export function GapTypeChip({ type, label }: { type: GapType; label: string }) {
  return <span className="gp-chip" title={label}>{ICON[type]} {GAP_SHORT[type] ?? label}</span>;
}
