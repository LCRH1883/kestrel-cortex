import { CalendarOutlined, DisplayIcon, PlusOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Popover, Spin } from "antd";
import { useState } from "react";
import { PlatformIcon, plural, StatusMark } from "../format";
import { isPrivateLabel } from "../privateColumns";
import type { ChatSourceSummary } from "../types";
import { DisplayOptions, GROUPINGS } from "./DisplayOptions";
import { shortZone } from "./Columns";
import type { Grouping } from "./types";

export const MAX_COLUMNS = 8;

/** Chats that have been read can be shown; ones still waiting or failed cannot. */
const showable = (s: ChatSourceSummary) => s.status === "ready" || s.status === "needs_review";

/** "Add a chat": the chats and private imports that are not columns yet. */
export function AddChat({ sources, loading, error, chosen, onChange }: {
  sources: ChatSourceSummary[];
  loading: boolean;
  error?: string;
  chosen: string[];
  onChange: (labels: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const full = chosen.length >= MAX_COLUMNS;
  const others = sources.filter((s) => !chosen.includes(s.label));
  return (
    <Popover trigger="click" placement="bottomRight" arrow={false} open={open} onOpenChange={setOpen} content={
      <div className="ctl-add" role="list" aria-label="Other chats">
        {error && <Alert type="error" showIcon title={error} />}
        {loading && <Spin size="small" />}
        {full && <p className="muted">{MAX_COLUMNS} columns is the most. Remove one to add another.</p>}
        {!loading && !others.length && <p className="muted">Every chat is on screen.</p>}
        {others.map((s) => (
          <div role="listitem" key={s.label}>
            <button type="button" className="chat-row" disabled={full || !showable(s)} aria-label={`Add ${s.title || s.label}`}
              onClick={() => { onChange([...chosen, s.label]); if (chosen.length) setOpen(false); }}>
              <PlatformIcon platform={s.platform} />
              <span className="chat-row-title">{s.title || s.label}</span>
              <span className="muted num">{plural(s.message_count, "message")}</span>
              <span className="chat-row-sub muted">
                {s.platform_label}{!isPrivateLabel(s.label) && <> · <span className="id">{s.label}</span></>}
                {s.status !== "ready" && <> <StatusMark status={s.status} label={s.status_label} /></>}
              </span>
            </button>
          </div>
        ))}
      </div>
    }>
      <Button type="primary" icon={<PlusOutlined />}>Add a chat</Button>
    </Popover>
  );
}

/** "Go to date": a date and time in the zone shown. */
export function GoToDate({ zone, disabled, onGo }: { zone: string; disabled: boolean; onGo: (local: string) => boolean }) {
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState("");
  const go = () => { if (date && onGo(date)) setOpen(false); };
  return (
    <Popover trigger="click" placement="bottomRight" arrow={false} open={open} onOpenChange={setOpen} content={
      <div className="ctl-goto">
        <Input autoFocus type="datetime-local" aria-label={`Date and time to go to, in ${zone}`} value={date}
          onChange={(e) => setDate(e.target.value)} onPressEnter={go} />
        <Button disabled={!date} onClick={go}>Go</Button>
        <span className="muted chat-small">Times in {zone}</span>
      </div>
    }>
      <Button icon={<CalendarOutlined />} disabled={disabled}>Go to date</Button>
    </Popover>
  );
}

const gapWords = (minutes: number) => `Pauses over ${Math.round((minutes / 60) * 10) / 10} h`;

/** The row above the columns: the words to find, what is shown, and Display. */
export function SideBar({ grouping, gapMinutes, tz, zone, browserZone, day, onOptions, onSearch }: {
  grouping: Grouping;
  gapMinutes: number;
  /** "" = this computer's zone. */
  tz: string;
  /** The zone in force. */
  zone: string;
  browserZone: string;
  /** The day at the top of the columns, in words. */
  day?: string;
  onOptions: (patch: { group?: Grouping; gap?: number; tz?: string }) => void;
  onSearch: (words: string) => void;
}) {
  return (
    <div className="ctl-bar-wrap"><div className="ctl-bar">
      <Input allowClear size="small" className="ctl-bar-find" prefix={<SearchOutlined />} placeholder="Search these chats" aria-label="Search the chats shown"
        onPressEnter={(e) => onSearch(e.currentTarget.value.trim())} onClear={() => onSearch("")} />
      {day && <strong className="ctl-in-view num" aria-live="polite" title="The day at the top of the timeline">{day}</strong>}
      <span className="toolbar-spacer" />
      <span className="ctl-bar-words">
        <span>{GROUPINGS.find((g) => g.value === grouping)?.label}</span>
        <span>{gapWords(gapMinutes)}</span>
        <span>{shortZone(zone)} time</span>
      </span>
      <Popover trigger="click" placement="bottomRight" arrow={false} content={
        <DisplayOptions grouping={grouping} gapMinutes={gapMinutes} tz={tz} browserZone={browserZone} onChange={onOptions} />
      }>
        <Button type="text" icon={<DisplayIcon />}>Display</Button>
      </Popover>
    </div></div>
  );
}
