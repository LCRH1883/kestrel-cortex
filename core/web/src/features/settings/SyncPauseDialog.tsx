import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Radio } from "antd";
import { useState } from "react";
import { formatDateTime, zoneParts } from "@caseorg/ui/time/zoneTime";
import { pauseSync, SYNC_STATUS_KEY } from "./syncApi";
import { pauseUntil, type PauseChoice } from "./syncPause";

const clock = (at: Date) => zoneParts(at) ?? { d: at.getDate(), h: at.getHours(), mi: at.getMinutes() };

/** "Pause sync…": for how long, and what waits meanwhile. */
export function SyncPauseDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [choice, setChoice] = useState<PauseChoice>("morning");
  const pause = useMutation({
    mutationFn: () => pauseSync(pauseUntil(choice, new Date(), clock)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: SYNC_STATUS_KEY });
      onClose();
    },
  });
  const now = new Date();
  const ends = (key: PauseChoice) => <span className="set-example">ends {formatDateTime(pauseUntil(key, now, clock))}</span>;
  return (
    <Modal
      open={open}
      title="Pause sync?"
      okText="Pause sync"
      cancelText="Cancel"
      confirmLoading={pause.isPending}
      onOk={() => pause.mutate()}
      onCancel={onClose}
      destroyOnHidden
    >
      <Radio.Group
        className="set-radios set-radios--column"
        aria-label="How long"
        value={choice}
        onChange={(e) => setChoice(e.target.value)}
        options={[
          { value: "hour", label: <>For 1 hour{ends("hour")}</> },
          { value: "morning", label: <>Until tomorrow morning{ends("morning")}</> },
          { value: "resume", label: "Until I resume" },
        ]}
      />
      <div className="set-how">
        <p>
          You can keep working. What you change here waits on this computer and goes to the server first when sync resumes.
          This computer stays connected.
        </p>
        <p>
          Changes made on the server wait too, including “not for court” and sealed marks: until you resume, this computer
          does not know about them.
        </p>
        <p>The longer the pause, the more likely it is that the same thing is changed in both places.</p>
      </div>
      {pause.isError && <Alert type="error" showIcon title={pause.error.message || "Could not pause. Sync goes on as before."} />}
    </Modal>
  );
}
