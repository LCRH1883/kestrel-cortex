// The keyboard shortcuts the app already has, for the "Keyboard shortcuts" help (press ?).

export interface Shortcut {
  keys: string;
  what: string;
}

export function shortcutGroups(mac: boolean): { title: string; items: Shortcut[] }[] {
  const mod = mac ? "⌘" : "Ctrl+";
  return [
    {
      title: "Anywhere",
      items: [
        { keys: `${mod}K`, what: "Search or jump to a page" },
        { keys: mac ? "⌘[  ⌘]" : "Alt+←  Alt+→", what: "Back and forward" },
        { keys: "?", what: "Show these shortcuts" },
      ],
    },
    {
      title: "Panels",
      items: [
        { keys: "[", what: "Show or hide the left panel" },
        { keys: "]", what: "Show or hide the right panel" },
        { keys: "\\", what: "Show or hide both panels" },
        { keys: "↑  ↓", what: "Move through a list" },
      ],
    },
    {
      title: "Reader",
      items: [
        { keys: "Select text", what: "New event, Add to existing event, Link to claim, Copy citation" },
        { keys: "Right-click", what: "The same actions as a menu" },
        { keys: "@", what: "In an event's own wording: link a person or organisation" },
      ],
    },
    {
      title: "Inbox",
      items: [
        { keys: "J  K", what: "Next and previous item" },
        { keys: "S  N  U", what: "Set aside, Not needed, Back to To sort" },
      ],
    },
    {
      title: "Drafts",
      items: [{ keys: `${mod}Shift+C`, what: "Insert a citation" }],
    },
  ];
}

/** Whether a key press asks for the shortcuts: "?" with no modifier, while not typing. */
export function asksForShortcuts(e: { key: string; metaKey?: boolean; ctrlKey?: boolean; altKey?: boolean }, typing: boolean) {
  return !typing && !e.metaKey && !e.ctrlKey && !e.altKey && e.key === "?";
}
