/** Runs on the source site. No network requests for missing resources. */
export function archiveBookmark(origin: string) {
  const code = `(function(){
    const app = ${JSON.stringify(origin)};
    if (!/^https?:$/.test(location.protocol) || !document.body) return alert("Open an HTTP or HTTPS page first.");
    const url = location.href, title = document.title.slice(0,300), time = new Date().toISOString();
    const doc = document.implementation.createHTMLDocument("");
    const copy = doc.importNode(document.documentElement,true);
    const images = copy.querySelectorAll("img");
    let budget = 8000000;
    images.forEach((img,i)=>{
      const src = document.images[i];
      if (!src || !src.complete || !src.naturalWidth || budget <= 0 || src.naturalWidth*src.naturalHeight > 4000000) return;
      if (src.currentSrc.startsWith("data:")) return;
      try {
        const canvas = document.createElement("canvas");
        canvas.width = src.naturalWidth;
        canvas.height = src.naturalHeight;
        canvas.getContext("2d").drawImage(src,0,0);
        const data = canvas.toDataURL();
        if (data.length <= Math.min(budget,2000000)) {
          img.src = data;
          budget -= data.length;
        }
      } catch {}
    });
    copy.querySelectorAll("script,iframe,object,embed,link,meta,base,source,template,input,textarea,select,button").forEach(el=>el.remove());
    [copy,...copy.querySelectorAll("*")].forEach(el=>{
      for(const a of Array.from(el.attributes)) if (/^(on|srcset$|nonce$|integrity$)/i.test(a.name)) el.removeAttribute(a.name);
    });
    const html = copy.outerHTML;
    if(html.length > 16000000) return alert("Page too large. Save as HTML and import the file.");
    const tab = window.open(app+"/archive-page#"+encodeURIComponent(location.origin),"_blank");
    if(!tab) return alert("Allow pop-ups or import a saved HTML file.");
    function ready(e){
      if(e.source !== tab || e.origin !== app || e.data !== "archive-ready") return;
      window.removeEventListener("message",ready);
      tab.postMessage({url,title,time,html},app);
    }
    window.addEventListener("message",ready);
    setTimeout(()=>window.removeEventListener("message",ready),120000);
  })();`;
  return "javascript:" + encodeURIComponent(code.replace(/\n\s*/g, " "));
}

export interface WebArchive {
  file: File;
  url: string;
  title: string;
  time: string;
  host: string;
}

/** Treat everything the source tab supplied as untrusted. Never render the markup in the app. */
export function readArchive(data: unknown, origin: string): WebArchive | null {
  if (!data || typeof data !== "object") return null;
  const { url, title, time, html } = data as Record<string, unknown>;
  if (typeof url !== "string" || url.length > 8192 || /[\x00-\x20]/.test(url) ||
      typeof title !== "string" || title.length > 300 || title.includes("\0") ||
      typeof time !== "string" || !Number.isFinite(Date.parse(time)) || new Date(time).toISOString() !== time ||
      typeof html !== "string" || !html || html.length > 16_000_000) return null;
  if (!URL.canParse(url)) return null;
  const address = new URL(url);
  if (!/^https?:$/.test(address.protocol) || address.origin !== origin || address.username || address.password) return null;
  const host = address.hostname;
  const metadata = JSON.stringify({ url, title, time }).replaceAll("--", "\\u002d\\u002d").replaceAll("<", "\\u003c");
  const file = new File([
    '\uFEFF<!DOCTYPE html>\n<!-- Browser snapshot ' + metadata + ' -->\n', html,
  ], host.slice(0, 100).replaceAll(":", "_") + "-" + time.replaceAll(":", "-") + ".html", { type: "text/html" });
  return { file, url, title, time, host };
}
