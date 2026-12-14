import { SearchOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Empty, Input, Modal, Segmented, Spin, Tag, Typography } from "antd";
import { useEffect, useMemo, useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { SearchResponse, SearchResult } from "../search/searchApi";
import type { BlockTargetKind } from "./draftsApi";

export interface PickedTarget {
  target_kind: BlockTargetKind;
  target_ref: string;
  target_label: string;
  target_url: string;
}

interface ClaimRow {
  local_id: string;
  title: string;
}

interface EvidenceRow {
  label: string;
  title?: string;
  filename?: string;
  current_version?: { number: number } | null;
}

type FilterKind = "all" | BlockTargetKind;

const KIND_LABELS: Record<BlockTargetKind, { label: string; color: string }> = {
  claim: { label: "Claim", color: "blue" },
  evidence: { label: "Evidence", color: "geekblue" },
  correspondence: { label: "Correspondence", color: "purple" },
  authority: { label: "Authority", color: "gold" },
  chronology: { label: "Chronology", color: "cyan" },
};

function mapSearchResult(code: string, r: SearchResult): PickedTarget | null {
  switch (r.kind) {
    case "claim": {
      const ref = r.local_id || r.label || r.key;
      const title = r.title || ref;
      return {
        target_kind: "claim",
        target_ref: ref,
        target_label: title.startsWith(ref) ? title : `${ref}: ${title}`,
        target_url: r.url || `/c/${code}/claims/${encodeURIComponent(ref)}`,
      };
    }
    case "evidence_item":
    case "evidence_passage": {
      const lbl = r.label || r.source_id || r.key;
      const pageSuffix = r.page ? ` p.${r.page}` : "";
      const ref = `${lbl}${pageSuffix}`;
      const title = r.title || r.filename || lbl;
      const url =
        r.url ||
        `/c/${code}/read/${encodeURIComponent(lbl)}?v=${r.version ?? 1}${r.page ? `&page=${r.page}` : ""}`;
      return {
        target_kind: "evidence",
        target_ref: ref,
        target_label: `${ref} · ${title}`,
        target_url: url,
      };
    }
    case "correspondence":
    case "email":
    case "message": {
      const ref = String(r.id ?? r.key);
      return {
        target_kind: "correspondence",
        target_ref: ref,
        target_label: r.title || r.label || r.excerpt.slice(0, 80) || `Correspondence ${ref}`,
        target_url: r.url || `/c/${code}/correspondence`,
      };
    }
    case "authority": {
      const ref = String(r.id ?? r.key);
      return {
        target_kind: "authority",
        target_ref: ref,
        target_label: r.title || r.label || `Authority ${ref}`,
        target_url: r.url || `/c/${code}/authorities`,
      };
    }
    case "chronology":
    case "event": {
      const ref = String(r.id ?? r.key);
      return {
        target_kind: "chronology",
        target_ref: ref,
        target_label: r.title || r.label || `Event ${ref}`,
        target_url: r.url || `/c/${code}/chronology`,
      };
    }
    default:
      return null;
  }
}

export function ReferencePickerModal({
  code,
  open,
  mode,
  initialExcerpt = "",
  onClose,
  onSelect,
}: {
  code: string;
  open: boolean;
  mode: "reference" | "block-link";
  initialExcerpt?: string;
  onClose: () => void;
  onSelect: (target: PickedTarget, excerpt: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [filter, setFilter] = useState<FilterKind>("all");
  const [excerpt, setExcerpt] = useState(initialExcerpt);

  useEffect(() => {
    if (open) {
      setQuery("");
      setDebouncedQuery("");
      setFilter("all");
      setExcerpt(initialExcerpt.slice(0, 300));
    }
  }, [open, initialExcerpt]);

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQuery(query.trim()), 180);
    return () => window.clearTimeout(t);
  }, [query]);

  // Baseline lists of claims and evidence so users can browse before typing.
  const claimsQ = useQuery({
    queryKey: ["picker-claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${encodeURIComponent(code)}/claims`),
    enabled: open,
    staleTime: 30_000,
  });

  const evidenceQ = useQuery({
    queryKey: ["picker-evidence", code, "all"],
    queryFn: () => api<EvidenceRow[]>(`proceedings/${encodeURIComponent(code)}/evidence?area=all`),
    enabled: open,
    staleTime: 30_000,
  });

  const searchQ = useQuery({
    queryKey: ["picker-search", code, debouncedQuery],
    queryFn: () =>
      api<SearchResponse>(
        `proceedings/${encodeURIComponent(code)}/search?q=${encodeURIComponent(debouncedQuery)}&limit=25&include_notes=0`,
      ),
    enabled: open && debouncedQuery.length > 0,
    staleTime: 10_000,
  });

  const items = useMemo<PickedTarget[]>(() => {
    let raw: PickedTarget[] = [];
    if (debouncedQuery.length > 0) {
      const results = searchQ.data?.results ?? [];
      const seen = new Set<string>();
      for (const r of results) {
        const mapped = mapSearchResult(code, r);
        if (!mapped) continue;
        const k = `${mapped.target_kind}:${mapped.target_ref}`;
        if (seen.has(k)) continue;
        seen.add(k);
        raw.push(mapped);
      }
      // Supplement with client-side filter over claims & evidence for instant partial matches.
      const low = debouncedQuery.toLowerCase();
      for (const c of claimsQ.data ?? []) {
        if (c.local_id.toLowerCase().includes(low) || c.title.toLowerCase().includes(low)) {
          const k = `claim:${c.local_id}`;
          if (!seen.has(k)) {
            seen.add(k);
            raw.push({
              target_kind: "claim",
              target_ref: c.local_id,
              target_label: `${c.local_id}: ${c.title}`,
              target_url: `/c/${code}/claims/${encodeURIComponent(c.local_id)}`,
            });
          }
        }
      }
      for (const ev of evidenceQ.data ?? []) {
        const lbl = ev.label;
        const ttl = ev.title || ev.filename || lbl;
        if (lbl.toLowerCase().includes(low) || ttl.toLowerCase().includes(low)) {
          const k = `evidence:${lbl}`;
          if (!seen.has(k)) {
            seen.add(k);
            const v = ev.current_version?.number ?? 1;
            raw.push({
              target_kind: "evidence",
              target_ref: lbl,
              target_label: `${lbl} · ${ttl}`,
              target_url: `/c/${code}/read/${encodeURIComponent(lbl)}?v=${v}&page=1`,
            });
          }
        }
      }
    } else {
      for (const c of (claimsQ.data ?? []).slice(0, 20)) {
        raw.push({
          target_kind: "claim",
          target_ref: c.local_id,
          target_label: `${c.local_id}: ${c.title}`,
          target_url: `/c/${code}/claims/${encodeURIComponent(c.local_id)}`,
        });
      }
      for (const ev of (evidenceQ.data ?? []).slice(0, 20)) {
        const ttl = ev.title || ev.filename || ev.label;
        const v = ev.current_version?.number ?? 1;
        raw.push({
          target_kind: "evidence",
          target_ref: ev.label,
          target_label: `${ev.label} · ${ttl}`,
          target_url: `/c/${code}/read/${encodeURIComponent(ev.label)}?v=${v}&page=1`,
        });
      }
    }
    if (filter !== "all") {
      raw = raw.filter((item) => item.target_kind === filter);
    }
    return raw;
  }, [code, debouncedQuery, searchQ.data, claimsQ.data, evidenceQ.data, filter]);

  const loading =
    (debouncedQuery.length > 0 && searchQ.isPending) ||
    (debouncedQuery.length === 0 && (claimsQ.isPending || evidenceQ.isPending));

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={560}
      destroyOnHidden
      title={mode === "reference" ? "Insert clickable reference" : "Link note block to case item"}
    >
      {mode === "block-link" && (
        <div className="rn-picker-excerpt">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            Block excerpt
          </Typography.Text>
          <Input
            size="small"
            value={excerpt}
            maxLength={300}
            onChange={(e) => setExcerpt(e.target.value)}
            placeholder="Short snippet of the note block being linked"
            aria-label="Block excerpt"
          />
        </div>
      )}

      <div className="rn-picker-search">
        <Input
          autoFocus
          prefix={<SearchOutlined />}
          placeholder="Search claims, evidence, correspondence and authorities…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          allowClear
          aria-label="Search case items"
        />
        <Segmented
          aria-label="Show"
          size="small"
          value={filter}
          onChange={(v) => setFilter(v as FilterKind)}
          options={[
            { label: "All", value: "all" },
            { label: "Claims", value: "claim" },
            { label: "Evidence", value: "evidence" },
            { label: "Correspondence", value: "correspondence" },
            { label: "Authorities", value: "authority" },
          ]}
        />
      </div>

      <div className="rn-picker-list" role="listbox" aria-label="Matching case items">
        {loading ? (
          <div style={{ padding: 24, textAlign: "center" }}>
            <Spin size="small" />
          </div>
        ) : items.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No matching items found" />
        ) : (
          items.map((item) => {
            const meta = KIND_LABELS[item.target_kind];
            return (
              <button
                key={`${item.target_kind}:${item.target_ref}`}
                type="button"
                role="option"
                className="rn-picker-item"
                onClick={() => {
                  onSelect(item, excerpt.trim() || item.target_label);
                  onClose();
                }}
              >
                <Tag color={meta.color} style={{ marginInlineEnd: 0, flex: "none" }}>
                  {meta.label}
                </Tag>
                <span className="rn-picker-label">{item.target_label}</span>
                <span className="rn-picker-ref mono muted">{item.target_ref}</span>
              </button>
            );
          })
        )}
      </div>
    </Modal>
  );
}
