import { App as AntApp, Typography } from "antd";
import { useEffect, useRef } from "react";
import { bookmarkletHref, bookmarkletSource } from "./bookmarklet";
import "./capture.css";

/**
 * How to add the "Send to Case Organizer" browser button: a link to drag to the bookmarks bar, three steps,
 * and the code to paste into a new bookmark where dragging is blocked. Shown in Arguments & law (left panel).
 */
export function BrowserButtonPanel() {
  const { message } = AntApp.useApp();
  const origin = window.location.origin;
  const link = useRef<HTMLAnchorElement>(null);

  // React refuses `javascript:` addresses in JSX, so the bookmarklet is set on the element directly.
  useEffect(() => {
    link.current?.setAttribute("href", bookmarkletHref(origin));
  }, [origin]);

  return (
    <div className="cap-button-panel" id="browser-button-panel">
      <a
        ref={link}
        className="cap-bookmarklet"
        draggable
        title="Drag this to your bookmarks bar"
        onClick={(e) => {
          e.preventDefault();
          message.info("Drag “Send to Cortex Case” to your bookmarks bar, then click it on a judgment.");
        }}
      >
        Send to Cortex Case
      </a>
      <ol>
        <li>Drag the button above to your browser's bookmarks bar.</li>
        <li>On CanLII or a court site, highlight a paragraph.</li>
        <li>Click the bookmark. This app opens with the page filled in; nothing is saved until you click Save.</li>
      </ol>
      <div className="muted">If dragging doesn't work, make a new bookmark and paste this as its address:</div>
      <Typography.Paragraph copyable={{ text: bookmarkletHref(origin), tooltips: ["Copy the code", "Copied"] }} style={{ margin: "4px 0 0" }}>
        <pre className="cap-code">{bookmarkletSource(origin)}</pre>
      </Typography.Paragraph>
      <div className="muted">It sends only the page address, its title and the text you highlighted.</div>
    </div>
  );
}
