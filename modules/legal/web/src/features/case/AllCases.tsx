import { PlusOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Input, Skeleton } from "antd";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { StartCaseModal } from "@caseorg/ui/cases/StartCaseModal";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow } from "@caseorg/ui/shell/parts";
import { DeleteCaseModal } from "./CaseTrash";

const STATUS: Record<string, string> = { active: "Active", stayed: "Stayed", closed: "Closed" };

/** Every case, with a way to start a new one. Choosing a case opens its Case page. */
export function AllCases({ current }: { current: string }) {
  const navigate = useNavigate();
  const [starting, setStarting] = useState(false);
  const [q, setQ] = useState("");
  const [deleting, setDeleting] = useState<Proceeding | null>(null);
  const rowMenu = useContextMenuAt();
  const cases = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const shown = useMemo(() => {
    const words = q.trim().toLowerCase();
    const all = [...(cases.data ?? [])].sort((a, b) => proceedingName(a).localeCompare(proceedingName(b)));
    if (!words) return all;
    return all.filter((p) =>
      [proceedingName(p), p.title, p.code, p.court_file_number, p.registry].join(" ").toLowerCase().includes(words),
    );
  }, [cases.data, q]);

  return (
    <>
      <h1 className="case-title">All cases</h1>
      <p className="case-sub">
        {cases.data ? `${cases.data.length} ${cases.data.length === 1 ? "case" : "cases"}` : "Loading…"}. Choose one to
        open it.
      </p>
      <div className="case-all-tools">
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setStarting(true)}>
          Start case
        </Button>
        {(cases.data?.length ?? 0) > 5 && (
          <Input.Search
            allowClear
            placeholder="Find a case by name, code or court file number"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            style={{ maxWidth: 360 }}
          />
        )}
      </div>
      {cases.isPending ? (
        <Skeleton active />
      ) : cases.isError ? (
        <p className="case-missing">The list of cases could not be loaded.</p>
      ) : shown.length === 0 ? (
        <p className="case-missing">{q ? "No case matches." : "No cases yet. Start one with just a name."}</p>
      ) : (
        <div className="case-all-list">
          {shown.map((p) => (
            <ListRow
              key={p.code}
              selected={p.code === current}
              title={proceedingName(p)}
              meta={p.code === current ? "open now" : undefined}
              trailing={p.is_synthetic ? <span className="case-all-tag">Synthetic</span> : undefined}
              secondary={[
                p.court_file_number || "Not filed",
                p.registry,
                STATUS[p.status] ?? p.status,
                `${p.parties.length} ${p.parties.length === 1 ? "party" : "parties"}`,
                `${p.claim_count} ${p.claim_count === 1 ? "claim" : "claims"}`,
              ]
                .filter(Boolean)
                .join(" · ")}
              onClick={() => navigate(`/c/${p.code}/case`)}
              {...rowMenu.bind(() => [
                { key: "open", label: "Open", onSelect: () => navigate(`/c/${p.code}/case`) },
                { type: "divider" },
                { key: "delete", label: "Delete case…", danger: true, onSelect: () => setDeleting(p) },
              ])}
            />
          ))}
        </div>
      )}
      {rowMenu.menu}
      <StartCaseModal open={starting} onClose={() => setStarting(false)} />
      <DeleteCaseModal
        code={deleting?.code ?? ""}
        label={deleting ? proceedingName(deleting) : ""}
        open={!!deleting}
        onClose={() => setDeleting(null)}
        onDeleted={() => deleting?.code === current && navigate("/", { replace: true })}
      />
    </>
  );
}
