import { Typography } from "antd";
import { useEffect, useRef } from "react";
import { archiveBookmark } from "./webArchive";
import "../capture/capture.css";

export function ArchiveButton() {
  const link = useRef<HTMLAnchorElement>(null);
  const href = archiveBookmark(window.location.origin);
  useEffect(() => { link.current?.setAttribute("href", href); }, [href]);
  return (
    <details style={{ margin: "12px 0" }}>
      <summary style={{ cursor: "pointer" }}>Archive a webpage</summary>
      {/^https?:$/.test(location.protocol) && location.hostname !== "tauri.localhost" ? (
        <>
          <a className="cap-bookmarklet" ref={link} draggable onClick={e => e.preventDefault()}>
            Archive to evidence
          </a>{" "}
          <Typography.Text copyable={{ text: href }}>Bookmark address</Typography.Text>
          <p className="note">
            Drag the link to your bookmarks bar. On the source page, load the content you need and click the bookmark.
            Review the address and case before importing. Hidden content and private links may be included.
          </p>
        </>
      ) : <p>Open the server app in a browser to install the archive bookmark.</p>}
      <p className="note">For more images and styling, save with SingleFile and drop the HTML file above.</p>
    </details>
  );
}
