import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { loadAnchors, loadOriginals, originalsKey, originalUrl } from "./evidenceData";
import { kindNames, type Entity, type SourceCitation } from "./entityData";

export function CitationList({ id, items }: { id: number; items: SourceCitation[] }) {
  return <ul className="entity-citations">{items.map(c => <li key={c.id}>
    <RefLink to={originalUrl(id, c.original_id, c.id)}>{c.filename} · v{c.version} · {c.locator}</RefLink>
    {c.quote && <blockquote>{c.quote}</blockquote>}
  </li>)}</ul>;
}

export function EntityEvidence({ id, entity }: { id: number; entity: Entity }) {
  return <div className="entity-evidence">
    <p className="metadata">{kindNames[entity.kind]} · Record #{entity.id}</p>
    {entity.identifier && <p><strong>{entity.namespace}</strong> · <span className="entity-identifier">{entity.identifier}</span></p>}
    {entity.aliases.length > 0 && <p><strong>Aliases</strong> · {entity.aliases.join(", ")}</p>}
    <CitationList id={id} items={entity.citations} />
  </div>;
}

export interface PickedCitation { id: number; original_id: number; description: string }
export function CitationPicker({ id, initialOriginal = 0, initialAnchor = 0, onChange, label = "Source citation" }: {
  id: number; initialOriginal?: number; initialAnchor?: number; label?: string; onChange: (item: PickedCitation | null) => void;
}) {
  const [fileId, setFileId] = useState(initialOriginal);
  const [anchorId, setAnchorId] = useState(initialAnchor);
  const files = useQuery({ queryKey: originalsKey(id), queryFn: ({ signal }) => loadOriginals(id, signal) });
  const anchors = useQuery({ queryKey: [...originalsKey(id), fileId, "anchors"], queryFn: ({ signal }) => loadAnchors(id, fileId, signal), enabled: !!fileId });
  const availableFiles = files.isSuccess ? files.data : [];
  const availableAnchors = anchors.isSuccess ? anchors.data : [];
  const file = availableFiles.find(f => f.id === fileId);
  const anchor = availableAnchors.find(a => a.id === anchorId);
  const description = file && anchor ? `${file.filename} · v${file.version} · ${anchor.locator}` : "";
  useEffect(() => {
    onChange(description ? { original_id: fileId, id: anchorId, description } : null);
  }, [fileId, anchorId, description, onChange]);
  return <div className="evidence-picker"><label>Original file<select value={fileId} onChange={e => {
    setFileId(Number(e.target.value)); setAnchorId(0); onChange(null);
  }}><option value="0">Choose an original</option>{availableFiles.map(f => <option key={f.id} value={f.id}>{f.filename} · v{f.version} · #{f.id}</option>)}</select></label>
    {files.isError && <Failure error={files.error} retry={() => void files.refetch()} />}
    {fileId > 0 && files.isSuccess && !file && <p role="alert">This original is unavailable. Choose another original.</p>}
    {file && <><label>{label}<select value={anchorId} onChange={e => setAnchorId(Number(e.target.value))} disabled={!anchors.isSuccess}>
      <option value="0">Choose a saved citation</option>{availableAnchors.map(a => <option key={a.id} value={a.id}>#{a.id} · {a.locator}{a.quote ? " · " + a.quote.slice(0, 80) : ""}</option>)}
    </select></label>{anchors.isError && <Failure error={anchors.error} retry={() => void anchors.refetch()} />}
      {anchorId > 0 && anchors.isSuccess && !anchor && <p role="alert">This citation is unavailable for the selected original.</p>}
      {anchors.isSuccess && !anchors.data.length && <p className="field-hint"><RefLink newTab to={originalUrl(id, fileId)}>Open original to save a citation</RefLink></p>}
      {anchor && <p className="field-hint"><RefLink newTab to={originalUrl(id, fileId, anchorId)}>Inspect selected citation</RefLink></p>}
    </>}
  </div>;
}
