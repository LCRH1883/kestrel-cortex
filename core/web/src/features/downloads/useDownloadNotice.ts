import { App } from "antd";
import { useEffect } from "react";
import { DOWNLOAD_NEWS, onLinkClick, type DownloadNews } from "./saveFile";

/** Saves the files behind download links, and says where a file went (only the desktop app does) or why there is none. */
export function useDownloadNotice() {
  const { message } = App.useApp();
  useEffect(() => {
    const show = (event: Event) => {
      const { name, ok, why } = (event as CustomEvent<DownloadNews>).detail;
      if (ok) void message.success(`Saved to Downloads: ${name}`);
      else void message.error({ key: "download-failed", content: why ?? "The download didn't finish. Try again.", duration: 6 });
    };
    window.addEventListener(DOWNLOAD_NEWS, show);
    document.addEventListener("click", onLinkClick);
    return () => {
      window.removeEventListener(DOWNLOAD_NEWS, show);
      document.removeEventListener("click", onLinkClick);
    };
  }, [message]);
}
