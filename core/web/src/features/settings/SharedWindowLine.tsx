import { ShareAltOutlined } from "@caseorg/ui/icons";
import { Tooltip } from "antd";
import { useSharedWindow } from "./useSharedWindow";
import "./sharedWindow.css";

/** Sidebar, above the account: this window is the app of another computer. Nothing shows in one's own app. */
export function SharedWindowLine({ username, collapsed }: { username: string; collapsed: boolean }) {
  if (!useSharedWindow()) return null;
  const words = `Shared by ${username}`;
  return (
    <Tooltip title="This is the app on another computer. Changes are saved there." placement="right" mouseEnterDelay={0.3}>
      <div className="rail-sync rail-shared" role="note" aria-label={words}>
        <ShareAltOutlined aria-hidden />
        {!collapsed && <span className="nav-label">{words}</span>}
      </div>
    </Tooltip>
  );
}
