import { LeftOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import type { PickOption } from "@caseorg/ui/menus/PickMenu";

/** Acts, regulations or both, in the lists and the search. */
export const KINDS: PickOption[] = [
  { value: "all", label: "All" },
  { value: "act", label: "Acts" },
  { value: "regulation", label: "Regulations" },
];

export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (n: number) => void }) {
  return (
    <div className="lg-pager">
      <Button size="small" type="text" icon={<LeftOutlined />} aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)} />
      <span className="num">Page {page} of {pages}</span>
      <Button size="small" type="text" icon={<RightOutlined />} aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)} />
    </div>
  );
}

export function sectionCount(count: number) {
  return count === 1 ? "1 section" : `${count.toLocaleString()} sections`;
}
