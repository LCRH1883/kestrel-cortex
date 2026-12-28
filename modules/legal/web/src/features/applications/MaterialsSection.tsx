import { DeleteOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Button, Input, Select } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../claims/menuKit";
import { attachApplicationMaterial, deleteApplicationMaterial } from "./api";
import { materialMenu } from "./applicationMenus";
import { AddToggle, SectionError, useRefresh } from "./applicationParts";
import {
  MATERIAL_ROLE_OPTIONS, MATERIAL_STATUS_OPTIONS, labelFor, type ApplicationDetail, type MaterialFilingStatus, type MaterialRole,
} from "./types";

interface RegisterDocsResponse {
  items: { id: number; display_label: string; official_title?: string }[];
}

/** The court documents the application uses, with a form to attach one (including papers served before filing). */
export function MaterialsSection({ code, application }: { code: string; application: ApplicationDetail }) {
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const refresh = useRefresh(code, application.id);
  const [error, setError] = useState<string | null>(null);
  const [showAddMaterial, setShowAddMaterial] = useState(false);
  const [matFamilyId, setMatFamilyId] = useState<number | null>(null);
  const [matRole, setMatRole] = useState<MaterialRole>("supporting_affidavit");
  const [matStatus, setMatStatus] = useState<MaterialFilingStatus>("served_unfiled");
  const [matNotes, setMatNotes] = useState("");
  const [matBusy, setMatBusy] = useState(false);

  const docsQuery = useQuery({
    queryKey: ["register-options", code],
    queryFn: () => api<RegisterDocsResponse>(`proceedings/${encodeURIComponent(code)}/documents`),
    enabled: Boolean(code),
  });

  const docOptions = (docsQuery.data?.items ?? []).map((d) => ({
    value: d.id,
    label: d.display_label || d.official_title || `Document #${d.id}`,
  }));

  async function handleAttachMaterial() {
    if (!matFamilyId) {
      setError("Select a court document to attach.");
      return;
    }
    setError(null);
    setMatBusy(true);
    try {
      await attachApplicationMaterial(code, application.id, {
        family_id: matFamilyId,
        role: matRole,
        filed_or_served: matStatus,
        notes: matNotes.trim() || undefined,
      });
      setMatFamilyId(null);
      setMatRole("supporting_affidavit");
      setMatStatus("served_unfiled");
      setMatNotes("");
      setShowAddMaterial(false);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not attach document.");
    } finally {
      setMatBusy(false);
    }
  }

  async function handleDeleteMaterial(matId: number) {
    setError(null);
    try {
      await deleteApplicationMaterial(code, application.id, matId);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove material.");
    }
  }

  return (
    <PanelSection title="Papers used" count={application.materials.length} extra={
      <AddToggle open={showAddMaterial} name="Add a document" onClick={() => setShowAddMaterial((v) => !v)} />
    }>
      <SectionError error={error} onClose={() => setError(null)} />
      {showAddMaterial && (
        <div className="apps-inline-form">
          <div className="apps-form-grid">
            <div className="apps-field">
              <label className="apps-field-label">Court document</label>
              <Select aria-label="Court document"
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Select from case documents…"
                value={matFamilyId ?? undefined}
                onChange={(v) => setMatFamilyId(v)}
                options={docOptions}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Role in application</label>
              <Select aria-label="Role in application"
                size="small"
                value={matRole}
                onChange={(v) => setMatRole(v)}
                options={MATERIAL_ROLE_OPTIONS}
              />
            </div>
            <div className="apps-field">
              <label className="apps-field-label">Filing / service status</label>
              <Select aria-label="Filing / service status"
                size="small"
                value={matStatus}
                onChange={(v) => setMatStatus(v)}
                options={MATERIAL_STATUS_OPTIONS}
              />
            </div>
          </div>
          <div className="apps-field">
            <label className="apps-field-label">Notes (optional)</label>
            <Input aria-label="Notes (optional)"
              size="small"
              placeholder="Service and filing notes"
              value={matNotes}
              onChange={(e) => setMatNotes(e.target.value)}
            />
          </div>
          <div className="apps-form-actions">
            <Button size="small" onClick={() => setShowAddMaterial(false)}>
              Cancel
            </Button>
            <Button size="small" type="primary" loading={matBusy} onClick={handleAttachMaterial}>
              Attach document
            </Button>
          </div>
        </div>
      )}
      {application.materials.length === 0 && !showAddMaterial && <p className="muted">No papers are attached yet.</p>}
      <ul className="court-lines">
        {application.materials.map((mat) => {
          const label = mat.family?.display_label || mat.family_title || mat.family_label
            || docOptions.find((d) => d.value === mat.family_id)?.label || `Document #${mat.family_id}`;
          return (
            <li key={mat.id} className="court-line"
              {...rowMenu.bind(() => materialMenu(kit, code, navigate, mat, label, () => handleDeleteMaterial(mat.id)))}>
              <div className="cell2">
                <span><RefLink to={documentsUrl(code, mat.family_id)}>{label}</RefLink></span>
                <span className="cell2-sub">
                  <span>{labelFor(MATERIAL_ROLE_OPTIONS, mat.role, mat.role_label)}</span>
                  <span>{labelFor(MATERIAL_STATUS_OPTIONS, mat.filed_or_served, mat.filed_or_served_label)}</span>
                </span>
                {mat.notes && <span className="cell2-sub">{mat.notes}</span>}
              </div>
              <Button size="small" type="text" icon={<DeleteOutlined aria-hidden />} aria-label={`Remove ${label}`} title="Remove from this application"
                onClick={() => handleDeleteMaterial(mat.id)} />
            </li>
          );
        })}
      </ul>
      {rowMenu.menu}
    </PanelSection>
  );
}
