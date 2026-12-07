import { ArrowUpOutlined, FileOutlined, FileTextOutlined, FolderOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Breadcrumb, Button, Spin } from "antd";
import { useState } from "react";
import { errorText, folderKey, formatBytes, listFolder } from "./api";
import type { FolderListing, PickedPath } from "./types";

function separator(root: string): string {
  return root.includes("\\") && !root.includes("/") ? "\\" : "/";
}

function crumbs(listing: FolderListing): { title: string; path: string }[] {
  const sep = separator(listing.root);
  const out = [{ title: "Import folder", path: listing.root }];
  const parts = listing.relative ? listing.relative.split(/[\\/]/).filter(Boolean) : [];
  let acc = listing.root.replace(/[\\/]+$/, "");
  for (const part of parts) {
    acc = `${acc}${sep}${part}`;
    out.push({ title: part, path: acc });
  }
  return out;
}

function join(listing: FolderListing, name: string): string {
  return `${listing.path.replace(/[\\/]+$/, "")}${separator(listing.root)}${name}`;
}

/**
 * Browse the server's import folder and pick one chat file (.txt / .zip) or a whole unzipped export folder
 * (the chat .txt plus its media). Folders open on click; chat files select on click.
 */
export function FolderPicker({
  value,
  onChange,
  disabled,
}: {
  value: PickedPath | null;
  onChange: (picked: PickedPath | null) => void;
  disabled?: boolean;
}) {
  const [path, setPath] = useState("");
  const listing = useQuery({ queryKey: folderKey(path), queryFn: () => listFolder(path) });
  const data = listing.data;

  if (listing.isError) {
    return <Alert type="error" showIcon title={errorText(listing.error)} />;
  }
  if (!data) {
    return (
      <div className="chat-imp-folder chat-imp-folder-empty">
        <Spin size="small" /> Loading the import folder…
      </div>
    );
  }

  const hasText = data.entries.some((e) => !e.dir && e.name.toLowerCase().endsWith(".txt"));
  const folderName = data.relative ? data.relative.split(/[\\/]/).filter(Boolean).pop() ?? data.path : "Import folder";
  const currentPicked = value?.dir && value.path === data.path;

  return (
    <div className="chat-imp-folder">
      <div className="chat-imp-folder-bar">
        <Button
          size="small"
          icon={<ArrowUpOutlined aria-hidden />}
          disabled={!data.parent || disabled}
          onClick={() => data.parent && setPath(data.parent)}
          aria-label="Up one folder"
        />
        <Breadcrumb
          className="chat-imp-crumbs"
          items={crumbs(data).map((c, i, all) => ({
            title:
              i === all.length - 1 ? (
                <span>{c.title}</span>
              ) : (
                <a
                  href="#"
                  onClick={(e) => {
                    e.preventDefault();
                    if (!disabled) setPath(c.path);
                  }}
                >
                  {c.title}
                </a>
              ),
          }))}
        />
        {listing.isFetching && <Spin size="small" />}
      </div>
      <ul className="chat-imp-entries" aria-label={`Contents of ${folderName}`}>
        {data.entries.length === 0 && <li className="chat-imp-entry-note">This folder is empty.</li>}
        {data.entries.map((e) => {
          const full = join(data, e.name);
          const selected = !!value && !value.dir && value.path === full;
          if (e.dir) {
            return (
              <li key={e.name}>
                <button
                  type="button"
                  className="chat-imp-entry"
                  disabled={disabled}
                  onClick={() => setPath(full)}
                  title="Open folder"
                >
                  <FolderOutlined aria-hidden />
                  <span className="chat-imp-entry-name">{e.name}</span>
                  <span className="chat-imp-entry-meta">folder</span>
                </button>
              </li>
            );
          }
          return (
            <li key={e.name}>
              <button
                type="button"
                className={`chat-imp-entry${selected ? " is-selected" : ""}`}
                disabled={disabled || !e.chat}
                aria-pressed={selected}
                onClick={() => onChange(selected ? null : { path: full, name: e.name, dir: false })}
                title={e.chat ? "Import this file" : "Not a chat export (.txt or .zip)"}
              >
                {e.chat ? <FileTextOutlined aria-hidden /> : <FileOutlined aria-hidden />}
                <span className="chat-imp-entry-name">{e.name}</span>
                <span className="chat-imp-entry-meta">
                  {selected ? "selected · " : ""}
                  {formatBytes(e.size)}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      <div className="chat-imp-folder-foot">
        <Button
          size="small"
          type={currentPicked ? "primary" : "default"}
          disabled={disabled || !hasText || !data.relative}
          onClick={() => onChange(currentPicked ? null : { path: data.path, name: folderName, dir: true })}
        >
          {currentPicked ? "Whole folder selected" : "Use this whole folder"}
        </Button>
        <span className="chat-imp-hint">
          {data.relative && hasText
            ? "Imports the chat .txt and stores every other file in this folder as an attachment. Subfolders are skipped."
            : "Open an export folder (with the chat .txt inside) to import it whole, or pick a single .txt or .zip."}
        </span>
      </div>
      {value && (
        <div className="chat-imp-picked">
          Selected: <span className="chat-imp-path">{value.path}</span>
          {value.dir ? " (whole folder)" : ""}
        </div>
      )}
    </div>
  );
}
