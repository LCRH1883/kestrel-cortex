import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

// Raw HTML is dropped, and images are never fetched: each becomes a plain link placeholder,
// so a preview cannot make outbound requests (Markdown with raw HTML or an external image).
const components: Components = {
  img: ({ src, alt }) => {
    const href = typeof src === "string" ? src : "";
    return (
      <a href={href || undefined} target="_blank" rel="noopener noreferrer nofollow" className="md-image-placeholder">
        [Image not loaded: {alt || href || "untitled"}]
      </a>
    );
  },
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow">
      {children}
    </a>
  ),
};

export function MarkdownPreview({ text }: { text: string }) {
  return (
    <div className="md-preview">
      <ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={components}>
        {text}
      </ReactMarkdown>
    </div>
  );
}
