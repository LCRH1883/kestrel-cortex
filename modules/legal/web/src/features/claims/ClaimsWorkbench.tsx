import { useQuery } from "@tanstack/react-query";
import { Result } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { lastKeys, writeLast } from "../lastOpened";
import { ClaimDetails } from "./ClaimDetails";
import { ClaimList } from "./ClaimList";
import { ClaimWorksheet } from "./ClaimWorksheet";
import { NewAllegationButton } from "./NewAllegationButton";
import { PanelFormContext, type PanelForm } from "./ui";

type RightTab = "source" | "details" | "form";

// Below 1280px the first-run widths leave the centre its 420px minimum with both panels open.
const NARROW_LIMITS = { left: { def: 280, max: 480 }, right: { def: 360, min: 300, max: 900 } };

/** Home screen: allegations (left) · allegation and its linked passages (centre) · source, details, forms (right). */
export function ClaimsWorkbench() {
  const { code = "", localId } = useParams();
  const navigate = useNavigate();
  /** The allegation opened automatically on arrival (not a user choice). */
  const autoPicked = useRef<string | undefined>(undefined);
  const source = useSourceParams();
  const [form, setForm] = useState<PanelForm | null>(null);
  const wide = typeof window === "undefined" || window.innerWidth >= 1280;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!proceeding,
  });

  // Open the first claim when a proceeding is chosen without one.
  useEffect(() => {
    if (!localId && claims.data?.length) {
      autoPicked.current = claims.data[0].local_id;
      navigate(`/c/${code}/claims/${claims.data[0].local_id}`, { replace: true });
    }
  }, [localId, claims.data, code, navigate]);

  // Remembered per case, so the proof map can start from the allegation last worked on here. The first
  // allegation opened automatically on arrival is not a choice, so it is not remembered.
  useEffect(() => {
    if (!localId) return;
    if (localId === autoPicked.current) {
      autoPicked.current = undefined;
      return;
    }
    writeLast(lastKeys.claim(code), localId);
  }, [code, localId]);

  // Opening a passage shows the Source tab.
  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);

  // A form belongs to the allegation it was opened on.
  useEffect(() => setForm(null), [code, localId]);
  useEffect(() => {
    if (!form && rightTab === "form") setRightTab(source.label ? "source" : "details");
  }, [form, rightTab, source.label]);

  const open = useCallback((f: PanelForm) => {
    setForm(f);
    setRightTab("form");
  }, []);
  const close = useCallback((key?: string) => setForm((cur) => (key && cur?.key !== key ? cur : null)), []);
  const forms = useMemo(() => ({ open, close }), [open, close]);

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const tabs = [
    {
      key: "source",
      label: "Source",
      children: <SourcePane code={code} claim={localId} />,
    },
    { key: "details", label: "Details", children: <ClaimDetails code={code} localId={localId} /> },
    ...(form ? [{ key: "form", label: form.title, children: form.node }] : []),
  ];

  return (
    <PanelFormContext.Provider value={forms}>
      <Workspace
        id="claims"
        // Rows carry ID, title, stance and counts: a little wider than the default.
        // The source reader needs room: the right panel may grow wider here.
        limits={wide ? { left: { def: 320, max: 480 }, right: { def: 520, min: 320, max: 900 } } : NARROW_LIMITS}
        reveal={{
          right: [source.label, source.anchor, form?.key].filter(Boolean).join("|") || undefined,
        }}
        left={{
          label: "Allegations",
          title: `Allegations${claims.data ? ` · ${claims.data.length}` : ""}`,
          extra: <NewAllegationButton code={code} />,
          content: (
            <ClaimList
              proceeding={proceeding}
              claims={claims.data}
              loading={claims.isPending}
              selected={localId}
              onSelect={(id) => navigate(`/c/${code}/claims/${id}`)}
            />
          ),
        }}
        right={{
          label: "Source and details",
          title: "Source and details",
          tabs,
          activeTab: rightTab,
          onTabChange: (k) => setRightTab(k as RightTab),
        }}
      >
        <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
          {localId ? (
            <ClaimWorksheet code={code} localId={localId} claims={claims.data} />
          ) : claims.data?.length === 0 ? (
            // A new case: say how allegations start instead of showing an empty page.
            <div className="pad" style={{ maxWidth: 560 }}>
              <p>No allegations yet. Add one here, or select a passage in a piece of evidence and choose Link to claim.</p>
              <NewAllegationButton code={code} primary />
            </div>
          ) : null}
        </div>
      </Workspace>
    </PanelFormContext.Provider>
  );
}
