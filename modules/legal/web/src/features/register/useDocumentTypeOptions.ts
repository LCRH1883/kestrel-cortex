import { useMemo, useState } from "react";
import type { DocumentTypeItem, DocumentTypeOption } from "./types";

/** The document types to choose from, grouped by class, or ranked by what is typed. */
export function useDocumentTypeOptions(loadedTypes: DocumentTypeOption[] | undefined, addedTypes: DocumentTypeItem[]) {
  const catalogueTypes = useMemo(() => {
    const byCode = new Map<string, DocumentTypeOption>();
    for (const dt of loadedTypes ?? []) {
      byCode.set(dt.code, dt);
    }
    for (const dt of addedTypes) {
      byCode.set(dt.code, dt);
    }
    return Array.from(byCode.values());
  }, [loadedTypes, addedTypes]);

  const [typeSearch, setTypeSearch] = useState("");

  const typeOptions = useMemo(() => {
    const groups = new Map<string, { label: string; options: { value: string; label: string; search: string }[] }>();
    for (const dt of catalogueTypes) {
      const gKey = `${dt.home_class}. ${dt.home_class_label}`;
      if (!groups.has(gKey)) groups.set(gKey, { label: gKey, options: [] });
      const formTag = dt.form_number ? ` (Form ${dt.form_number})` : "";
      groups.get(gKey)!.options.push({
        value: dt.code,
        label: `${dt.name}${formTag}`,
        search: `${dt.name} ${dt.form_number} ${dt.form_number ? `form ${dt.form_number}` : ""} ${dt.aliases.join(" ")} ${dt.home_class_label}`.toLowerCase(),
      });
    }
    return Array.from(groups.values());
  }, [catalogueTypes]);

  // While searching, show one flat list ranked so Enter picks the best match: an exact form
  // number ("Form 1" / "1") first, then names starting with the text, then everything else.
  const searchedTypeOptions = useMemo(() => {
    const q = typeSearch.trim().toLowerCase().replace(/\s+/g, " ");
    if (!q) return null;
    const formQ = q.replace(/^form\s*/, "");
    const rank = (dt: DocumentTypeOption) => {
      const form = (dt.form_number ?? "").toLowerCase();
      if (formQ && form === formQ) return 0;
      if (dt.name.toLowerCase().startsWith(q)) return 1;
      if (dt.aliases.some((a) => a.toLowerCase().startsWith(q))) return 2;
      return 3;
    };
    return catalogueTypes
      .map((dt) => {
        const form = dt.form_number ? `form ${dt.form_number}` : "";
        const search = `${dt.name} ${dt.form_number} ${form} ${dt.aliases.join(" ")} ${dt.home_class_label}`.toLowerCase();
        return { dt, r: rank(dt), hit: search.includes(q) };
      })
      .filter((x) => x.r < 3 || x.hit)
      .sort(
        (a, b) =>
          a.r - b.r || Number(!!a.dt.is_custom) - Number(!!b.dt.is_custom) || a.dt.name.localeCompare(b.dt.name),
      )
      .map(({ dt }) => ({
        value: dt.code,
        label: `${dt.name}${dt.form_number ? ` (Form ${dt.form_number})` : ""}`,
      }));
  }, [catalogueTypes, typeSearch]);

  return { catalogueTypes, typeSearch, setTypeSearch, typeOptions, searchedTypeOptions };
}
