import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button } from "antd";
import type { ReactNode } from "react";
import { PlusOutlined } from "@caseorg/ui/icons";
import type { ProceedingParty } from "@caseorg/api-client/api";

type Tone = "ok" | "warn" | "bad" | "neutral";

export const dispositionTone = (disposition: string): Tone =>
  disposition === "granted" ? "ok"
    : ["granted_modified", "adjourned", "reserved"].includes(disposition) ? "warn"
      : ["refused", "withdrawn"].includes(disposition) ? "bad" : "neutral";

export const stanceTone = (stance: string): Tone =>
  stance === "consents" ? "ok" : stance === "opposes" ? "bad" : stance === "partly" ? "warn" : "neutral";

export function partyLabel(
  party: { id?: number; name?: string } | null | undefined, fallbackName: string | null | undefined,
  partyId: number | null | undefined, parties: ProceedingParty[],
): string {
  return party?.name || fallbackName || parties.find((p) => p.id === partyId)?.name || "Unknown party";
}

/** Reload an application and the list after a change. */
export function useRefresh(code: string, appId: number) {
  const queryClient = useQueryClient();
  return async () => {
    await queryClient.invalidateQueries({ queryKey: ["application", code, appId] });
    await queryClient.invalidateQueries({ queryKey: ["applications", code] });
    await queryClient.invalidateQueries({ queryKey: ["order-requirements", code] });
  };
}

export function SectionError({ error, onClose }: { error: string | null; onClose: () => void }) {
  return error ? <Alert type="error" showIcon title={error} closable={{ onClose }} /> : null;
}

/** "+ Add" beside a section title: opens its form, and closes it again. */
export function AddToggle({ open, name, onClick, children = "Add" }: {
  open: boolean; name: string; onClick: () => void; children?: ReactNode;
}) {
  return (
    <Button size="small" type="text" icon={open ? undefined : <PlusOutlined aria-hidden />} aria-label={open ? `Cancel: ${name}` : name}
      aria-expanded={open} onClick={onClick}>
      {open ? "Cancel" : children}
    </Button>
  );
}
