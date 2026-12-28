import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Tabs } from "antd";
import { listCalendarAccounts, listCourtDates } from "./api";
import { CalendarAccountsTab } from "./CalendarAccountsTab";
import { CalendarSyncTab } from "./CalendarSyncTab";
import { CourtDatesTab } from "./CourtDatesTab";
import { useWorking } from "./useWorking";
import "./calendar.css";

interface Props {
  code: string;
  open: boolean;
  onClose: () => void;
  /** A court date to point out: the dates tab opens with it shown at the top and its row selected. */
  focusId?: number | null;
}

/** Court dates and the calendars outside the app they are sent to. */
export function CourtCalendarModal({ code, open, onClose, focusId = null }: Props) {
  const qc = useQueryClient();
  const work = useWorking();
  const dates = useQuery({ queryKey: ["court-dates", code], queryFn: () => listCourtDates(code), enabled: open && !!code });
  const accountsQuery = useQuery({ queryKey: ["calendar-accounts"], queryFn: listCalendarAccounts, enabled: open });
  const accounts = accountsQuery.data?.accounts ?? [];

  async function refreshAll() {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ["court-dates", code] }),
      qc.invalidateQueries({ queryKey: ["calendar-accounts"] }),
      qc.invalidateQueries({ queryKey: ["calendar-targets", code] }),
      qc.invalidateQueries({ queryKey: ["calendar-preview", code] }),
    ]);
  }

  return (
    <Modal open={open} onCancel={onClose} footer={null} width={900} title={`Court dates and calendars · ${code}`}>
      <p className="cal-quiet">
        Only court dates, hearings and order deadlines are sent, one way. Evidence, correspondence and the chronology never are.
      </p>
      {work.error && <Alert className="cal-alert" type="error" showIcon closable onClose={work.clearError} title={work.error} />}
      <Tabs
        key={focusId ? `focus-${focusId}` : "tabs"}
        defaultActiveKey={focusId ? "dates" : undefined}
        items={[
          {
            key: "sync",
            label: "Sync to calendar",
            children: <CalendarSyncTab code={code} open={open} accounts={accounts} work={work} onChanged={refreshAll} />,
          },
          {
            key: "dates",
            label: `Court and trial dates (${dates.data?.court_dates.length ?? 0})`,
            children: <CourtDatesTab code={code} dates={dates.data?.court_dates} focusId={focusId} work={work} onChanged={refreshAll} onLeave={onClose} />,
          },
          {
            key: "accounts",
            label: `Calendar accounts (${accounts.length})`,
            children: <CalendarAccountsTab accounts={accounts} onChanged={refreshAll} />,
          },
        ]}
      />
    </Modal>
  );
}
