import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { useMatch, useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { FolderOpenOutlined } from "@caseorg/ui/icons";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { caseGuardState } from "./caseGuardState";

/**
 * Every /c/<code>/… screen: when no case has that code (an old bookmark, a deleted case), say so plainly instead of
 * showing the screen with half its parts failing to load.
 */
export function CaseGuard({ children }: { children: ReactNode }) {
  const code = useMatch("/c/:code/*")?.params.code;
  const navigate = useNavigate();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const codes = proceedings.data?.map((p) => p.code);
  const [recheckedFor, setRecheckedFor] = useState<string | null>(null);
  const known = !code || !codes || codes.includes(code);
  useEffect(() => {
    if (known || !code || recheckedFor === code) return;
    void proceedings.refetch().finally(() => setRecheckedFor(code));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, known, recheckedFor]);
  if (caseGuardState(code, codes, recheckedFor === code) !== "missing") return <>{children}</>;
  return (
    <EmptyState
      icon={<FolderOpenOutlined />}
      title="Case not found"
      actions={<Button type="primary" onClick={() => navigate("/")}>Open your cases</Button>}
    >
      There is no case with code {code}. It may have been deleted (see Deleted cases in the case menu).
    </EmptyState>
  );
}
