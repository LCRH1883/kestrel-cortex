import { useQuery } from "@tanstack/react-query";
import { Button, Modal, Skeleton } from "antd";
import { api } from "@caseorg/api-client/api";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { checkLines, checkTitle, checkTone, type BackupCheck } from "./backupCheckWords";
import { isDesktopApp } from "./desktopBridge";
import { StatusBand } from "./SettingsParts";
import type { BackupRecordItem } from "./settingsTypes";

/** "Check this backup…": reads one saved backup from start to end. It changes nothing; Cancel stops waiting for it. */
export function BackupCheckDialog({ backup, onClose }: { backup: BackupRecordItem | null; onClose: () => void }) {
  const check = useQuery({
    queryKey: ["settings-backup-check", backup?.id],
    queryFn: ({ signal }) => api<BackupCheck>(`settings/backups/${backup?.id}/check`, { method: "POST", signal }),
    enabled: backup !== null,
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const done = check.data;
  return (
    <Modal
      open={backup !== null}
      title={backup ? `Check the backup of ${formatDateTime(backup.created_at)}` : ""}
      footer={<Button onClick={onClose}>{check.isFetching ? "Cancel" : "Close"}</Button>}
      onCancel={onClose}
      destroyOnHidden
    >
      {check.isFetching ? (
        <div role="status" className="set-how">
          <p>Checking. This changes nothing, and can take several minutes for a large backup.</p>
          <ol>
            <li>The file and its parts are compared with their fingerprints.</li>
            <li>Every evidence file in it is compared with its own fingerprint.</li>
            <li>The database part is read to the end and its records are counted.</li>
          </ol>
          <Skeleton active title={false} paragraph={{ rows: 2 }} />
        </div>
      ) : check.isError ? (
        <StatusBand tone="warn" role="alert" title={check.error.message || "The check could not finish. Nothing was changed."} />
      ) : done && (
        <>
          <StatusBand tone={checkTone(done)} role={done.ok ? "status" : "alert"} title={checkTitle(done)}>
            {checkLines(done).join(" ")}
          </StatusBand>
          {done.ok && !isDesktopApp() && <OperatorSteps filename={backup?.filename ?? ""} />}
        </>
      )}
    </Modal>
  );
}

/** Going back to a backup affects every computer that syncs with a server, so its operator does it by hand. */
function OperatorSteps({ filename }: { filename: string }) {
  return (
    <div className="set-how">
      <h3>To go back to this backup</h3>
      <p>This replaces everything on the server, for every connected computer. Whoever runs the server does it:</p>
      <ol>
        <li>Make a new backup of the present state first.</li>
        <li>Ask everyone to stop working, then stop the background worker.</li>
        <li>
          In the app’s container, run <code>python manage.py restore /backups/{filename} --yes --force</code> (use your own
          backup folder if it is not <code>/backups</code>).
        </li>
        <li>Restart the app and the worker.</li>
        <li>On each connected computer, open Settings › Sync and choose Compare and continue.</li>
      </ol>
    </div>
  );
}
