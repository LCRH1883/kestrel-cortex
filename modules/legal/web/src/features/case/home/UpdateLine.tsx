import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import type { UpdatesStatusData } from "@caseorg/core-web/features/settings/UpdatesSection";
import { showOnHome } from "@caseorg/core-web/features/settings/updateWords";
import { useSharedWindow } from "@caseorg/core-web/features/settings/useSharedWindow";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { readLast, writeLast } from "../../lastOpened";

const PUT_AWAY = "update-put-away";

/** For the server owner: a newer version is out. Put away, it stays away until a newer one still. */
export function UpdateLine() {
  const shared = useSharedWindow();
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api<{ server_owner?: boolean }>("auth/session"),
    enabled: !shared,
  });
  const updates = useQuery({
    queryKey: ["settings-updates"],
    queryFn: () => api<UpdatesStatusData>("settings/updates"),
    enabled: !shared && session.data?.server_owner === true,
    staleTime: 10 * 60_000,
  });
  const [putAway, setPutAway] = useState(() => readLast(PUT_AWAY));
  const version = updates.data?.newer?.version;
  if (shared || !version || !showOnHome(version, putAway)) return null;
  const hide = () => {
    writeLast(PUT_AWAY, version);
    setPutAway(version);
  };
  return (
    <p className="home-update" role="note">
      <StatusChip tone="info">Update</StatusChip>
      <span>Version {version} is available.</span>
      <Link to="/settings?section=general">Open updates</Link>
      <Button type="text" size="small" aria-label={`Hide the line about version ${version}`} onClick={hide}>Hide</Button>
    </p>
  );
}
