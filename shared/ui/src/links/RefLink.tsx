import type { MouseEvent, ReactNode } from "react";
import { Link } from "react-router-dom";
import "./links.css";

/**
 * A reference to another item, as a real link: click opens it, ⌘/Ctrl-click or a middle click
 * opens a new tab, and Back returns here. Keep the text the same as the plain reference
 * (e.g. wrap the `.id` span), so only the underline says "this goes somewhere".
 */
export function RefLink({
  to,
  children,
  title,
  className,
  newTab,
  onClick,
}: {
  to: string;
  children: ReactNode;
  title?: string;
  className?: string;
  newTab?: boolean;
  /** Prevent the default to do something else than follow the link. */
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  return (
    <Link
      to={to}
      title={title}
      target={newTab ? "_blank" : undefined}
      rel={newTab ? "noopener noreferrer" : undefined}
      className={`ref-link${className ? ` ${className}` : ""}`}
      onClick={(e) => {
        e.stopPropagation(); // a reference inside a clickable row opens the reference, not the row
        onClick?.(e);
      }}
    >
      {children}
    </Link>
  );
}
