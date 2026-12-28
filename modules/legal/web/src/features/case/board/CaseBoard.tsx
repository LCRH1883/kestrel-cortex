import { DownOutlined, HolderOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Dropdown } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { boardLanes, stageMark, type CaseStage } from "./board";
import { moveCase } from "./stagesApi";

const STATUS: Record<string, string> = { active: "Active", stayed: "Stayed", closed: "Closed" };

/**
 * All cases as a board: one lane per stage, each case a plain row of its lane. Drag a row by its handle to another
 * lane, or use "Move to stage" on the row. Moving a case changes only its stage; the move is in the activity log.
 */
export function CaseBoard({ cases, stages, current }: { cases: Proceeding[]; stages: CaseStage[]; current: string }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<number | null | undefined>(undefined);
  const lanes = boardLanes(cases, stages);
  const shown = stages.filter((s) => !s.hidden).sort((a, b) => a.position - b.position);

  async function move(p: Proceeding, stage: number | null) {
    if ((p.stage ?? null) === stage) return;
    const before = qc.getQueryData<Proceeding[]>(["proceedings"]);
    const name = shown.find((s) => s.id === stage)?.name ?? "";
    qc.setQueryData<Proceeding[]>(["proceedings"], (all) =>
      all?.map((x) => (x.code === p.code ? { ...x, stage, stage_name: name } : x)),
    );
    try {
      await moveCase(p.code, stage);
      message.success(`${proceedingName(p)} moved to ${name || "No stage"}.`);
    } catch (err) {
      qc.setQueryData(["proceedings"], before);
      message.error(err instanceof ApiError ? err.message : "Couldn't move the case.");
    }
    await qc.invalidateQueries({ queryKey: ["proceeding", p.code] });
  }

  return (
    <div className="cb-board" role="list" aria-label="Cases by stage">
      {lanes.map((lane) => (
        <section
          key={lane.stageId ?? "none"}
          role="listitem"
          aria-label={`${lane.name}, ${lane.cases.length} ${lane.cases.length === 1 ? "case" : "cases"}`}
          className={over === lane.stageId && dragging ? "cb-lane cb-lane--over" : "cb-lane"}
          onDragOver={(e) => {
            if (!dragging) return;
            e.preventDefault();
            setOver(lane.stageId);
          }}
          onDragLeave={() => setOver(undefined)}
          onDrop={(e) => {
            e.preventDefault();
            const p = cases.find((c) => c.code === dragging);
            if (p) void move(p, lane.stageId);
            setDragging(null);
            setOver(undefined);
          }}
        >
          <div className="cb-lane-head">
            <span className={`dot ${stageMark(lane.name).mark}`} aria-hidden />
            <h2>{lane.name}</h2>
            <span className="muted num">{lane.cases.length}</span>
          </div>
          {lane.cases.length === 0 && <div className="cb-empty">Drop a case here</div>}
          {lane.cases.map((p) => (
            <div key={p.code} className={`cb-row${p.code === current ? " cb-row--current" : ""}${dragging === p.code ? " cb-row--drag" : ""}`}>
              <span
                className="cb-grip"
                draggable
                title="Drag to another stage"
                aria-hidden
                onDragStart={(e) => {
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData("text/plain", p.code);
                  setDragging(p.code);
                }}
                onDragEnd={() => {
                  setDragging(null);
                  setOver(undefined);
                }}
              >
                <HolderOutlined />
              </span>
              <div className="cb-text">
                <button type="button" className="cb-open" onClick={() => navigate(`/c/${p.code}/case`)}>{proceedingName(p)}</button>
                {p.title && p.title !== proceedingName(p) && <span className="cb-sub">{p.title}</span>}
                <span className="cb-sub">{p.court_file_number || "Not filed"}</span>
                <span className="cb-sub">
                  {[STATUS[p.status] ?? p.status, `${p.claim_count} ${p.claim_count === 1 ? "claim" : "claims"}`,
                    p.code === current ? "Open now" : ""].filter(Boolean).join(" · ")}
                </span>
              <Dropdown
                trigger={["click"]}
                menu={{
                  items: [
                    { key: "none", label: "No stage", disabled: p.stage == null },
                    ...shown.map((s) => ({ key: String(s.id), label: s.name, disabled: p.stage === s.id })),
                  ],
                  onClick: ({ key }) => void move(p, key === "none" ? null : Number(key)),
                }}
              >
                <Button size="small" type="text" aria-label={`Move ${proceedingName(p)} to stage`} className="cb-move">
                  Move to stage <DownOutlined aria-hidden />
                </Button>
              </Dropdown>
              </div>
            </div>
          ))}
        </section>
      ))}
    </div>
  );
}
