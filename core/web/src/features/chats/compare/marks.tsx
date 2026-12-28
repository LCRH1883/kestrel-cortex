import {
  ArrowLeftOutlined, ArrowRightOutlined, CheckOutlined, CloseOutlined, EllipsisOutlined, FieldTimeOutlined, MinusOutlined,
  PaperClipOutlined, PlusSquareOutlined, QuestionCircleOutlined, SwapOutlined, UserOutlined,
} from "@caseorg/ui/icons";
import type { ReactNode } from "react";
import type { CompareStatus } from "./compareApi";
import type { ReviewDecision } from "./savedApi";

/** An icon for every status, always next to its word, so the column reads without colour. */
const ICON: Record<CompareStatus, ReactNode> = {
  identical: <CheckOutlined />,
  text_differs: <PlusSquareOutlined />,
  time_differs: <FieldTimeOutlined />,
  sender_differs: <UserOutlined />,
  order_differs: <SwapOutlined />,
  only_a: <ArrowLeftOutlined />,
  only_b: <ArrowRightOutlined />,
  media_differs: <PaperClipOutlined />,
  media_unavailable: <QuestionCircleOutlined />,
  outside_coverage: <EllipsisOutlined />,
  uncertain: <QuestionCircleOutlined />,
};

export function CompareMark({ status, label }: { status: CompareStatus; label: string }) {
  return <span className="cmp-mark" data-status={status}>{ICON[status]} {label}</span>;
}

const REVIEW_ICON: Record<ReviewDecision, ReactNode> = {
  confirmed: <CheckOutlined />, rejected: <CloseOutlined />, rematched: <SwapOutlined />,
};

export function ReviewMark({ decision, label }: { decision?: ReviewDecision; label: string }) {
  return <span className="chat-status">{decision ? REVIEW_ICON[decision] : <MinusOutlined />} {label}</span>;
}
