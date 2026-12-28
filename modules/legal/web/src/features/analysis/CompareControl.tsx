import { CloseOutlined, DownOutlined, EyeOutlined, SwapOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Popover, Radio, Select, Tooltip } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyLinkItem, useMenuKit } from "../claims/menuKit";

const MODE_HELP = {
  union: "Counts what any chosen case may see; each record lists the cases it is visible in.",
  strict: "Counts only what this case may see; other cases only add their tags.",
};

/** Views whose read-outs change with compared cases; the others show only this case. */
export const COMPARE_VIEWS = "Overview, Map, Incidents, Timeline, Key events and Prepare presentation";

/** The compared cases and visibility mode in the URL, and the way to change them. */
function useCompare() {
  const [params, setParams] = useSearchParams();
  const compare = params
    .getAll("compare")
    .flatMap((c) => c.split(","))
    .filter(Boolean);
  const mode: "union" | "strict" = params.get("mode") === "strict" ? "strict" : "union";
  function change(next: { compare?: string[]; mode?: "union" | "strict" }) {
    setParams((prev) => {
      const q = new URLSearchParams(prev);
      if (next.compare) {
        q.delete("compare");
        for (const c of next.compare) q.append("compare", c);
      }
      const m = next.mode ?? mode;
      if (m === "strict") q.set("mode", "strict");
      else q.delete("mode");
      return q;
    });
  }
  return { compare, mode, change };
}

/** Which cases to compare with, and what counts: in the Compare popover and in a screen's Display menu. */
export function CompareFields({ code }: { code: string }) {
  const { compare, mode, change } = useCompare();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const links = useQuery({ queryKey: linkedCasesKey(code), queryFn: () => linkedCasesApi.list(code) });
  const linkedCodes = new Set((links.data ?? []).map((l) => l.case.code));
  // Linked cases first, then the rest in their usual order.
  const otherCases = (proceedings.data ?? [])
    .filter((p) => p.code !== code)
    .sort((a, b) => Number(linkedCodes.has(b.code)) - Number(linkedCodes.has(a.code)));
  return (
    <div className="an-compare-fields">
      <Select
        mode="multiple"
        aria-label="Compare with"
        placeholder="Only this case"
        value={compare}
        loading={proceedings.isPending}
        notFoundContent="No other cases"
        options={otherCases.map((c) => ({
          value: c.code,
          label: `${c.code} · ${proceedingName(c)}${linkedCodes.has(c.code) ? " (linked)" : ""}`,
        }))}
        onChange={(v: string[]) => change({ compare: v })}
      />
      {(compare.length > 0 || mode === "strict") && (
        <>
          <Radio.Group
            aria-label="Visibility"
            value={mode}
            onChange={(e) => change({ mode: e.target.value as "union" | "strict" })}
            options={[
              { value: "union", label: "Union" },
              { value: "strict", label: "Strict" },
            ]}
          />
          <p className="an-note">{MODE_HELP[mode]}</p>
        </>
      )}
    </div>
  );
}

/**
 * "Compare: Only this case ▾" in the analysis tab bar: the one place to choose compared cases and the visibility
 * mode. Both live in the URL (compare=C2, repeatable; mode=strict), which every tab link carries (see
 * ./selection.ts), so the choice survives switching tabs. On views that show only this case the control is
 * shown but inactive, with a tooltip saying where comparison applies.
 */
export function CompareControl({ code, enabled }: { code: string; enabled: boolean }) {
  const [open, setOpen] = useState(false);
  const { compare, mode, change } = useCompare();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  // Right-click: the popover's choices without opening it (only where comparison applies).
  const menuProps = bind(() =>
    enabled
      ? [
          { key: "choose", label: "Choose cases…", icon: <SwapOutlined />, onSelect: () => setOpen(true) },
          {
            key: "clear",
            label: "Only this case",
            icon: <CloseOutlined />,
            disabled: compare.length === 0,
            reason: "No other case is compared",
            onSelect: () => change({ compare: [] }),
          },
          {
            key: "mode",
            label: mode === "strict" ? "Visibility: union" : "Visibility: strict",
            icon: <EyeOutlined />,
            disabled: compare.length === 0,
            reason: "Choose a case to compare with first",
            onSelect: () => change({ mode: mode === "strict" ? "union" : "strict" }),
          },
          { type: "divider" as const },
          copyLinkItem(kit, `${window.location.pathname}${window.location.search}`, "Copy link to this view"),
        ]
      : [],
  );

  const value = compare.length === 0 ? "Only this case" : `${compare.join(", ")}${mode === "strict" ? " · strict" : ""}`;
  const button = (
    <button
      type="button"
      className="an-tabbar-tool an-compare"
      aria-disabled={enabled ? undefined : true}
      aria-haspopup={enabled ? "dialog" : undefined}
      aria-expanded={enabled ? open : undefined}
      onClick={enabled ? undefined : (e) => e.preventDefault()}
      {...menuProps}
    >
      <span className="an-tabbar-tool-label">Compare:</span>
      <span className="an-compare-value">{value}</span>
      <DownOutlined aria-hidden className="an-tabbar-tool-caret" />
    </button>
  );

  if (!enabled) {
    return (
      <Tooltip title={`This view shows only this case. Compared cases apply on ${COMPARE_VIEWS}, and are kept when you go back.`}>
        {button}
      </Tooltip>
    );
  }

  return (
    <>
      {menu}
      <Popover
        trigger="click"
        placement="bottomLeft"
        open={open}
        onOpenChange={setOpen}
        content={
          <div className="an-compare-pop" role="group" aria-label="Compare cases">
            <CompareFields code={code} />
            <p className="an-note">Kept when you switch tabs. Applies on {COMPARE_VIEWS}.</p>
          </div>
        }
      >
        {button}
      </Popover>
    </>
  );
}
