import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { isSharedWindow } from "./desktopBridge";
import type { AppMeta } from "./settingsTypes";

/** True when this window shows the app of another computer. The server says so; the window's own mark answers sooner. */
export function useSharedWindow(): boolean {
  const meta = useQuery({ queryKey: ["app-meta"], queryFn: () => api<AppMeta>("meta") });
  return isSharedWindow() || meta.data?.shared === true;
}
