import type { SlashItem } from "./richNoteCommands";

/** The "/" being typed: where it is in the text, and where its menu opens. */
export interface SlashState {
  from: number;
  to: number;
  query: string;
  top: number;
  left: number;
}

interface Props {
  slash: SlashState;
  items: SlashItem[];
  activeIndex: number;
  onHover: (index: number) => void;
  onPick: (item: SlashItem) => void;
}

/** The list of commands that opens when "/" is typed. */
export function RichNoteSlashMenu({ slash, items, activeIndex, onHover, onPick }: Props) {
  return (
    <div
      className="rn-slash-menu"
      role="listbox"
      aria-label="Insert block"
      style={{ top: slash.top, left: slash.left }}
    >
      {items.map((item, idx) => (
        <button
          key={item.id}
          type="button"
          role="option"
          aria-selected={idx === activeIndex}
          className={`rn-slash-item${idx === activeIndex ? " is-active" : ""}`}
          onMouseDown={(e) => {
            e.preventDefault();
            onPick(item);
          }}
          onMouseEnter={() => onHover(idx)}
        >
          <span className="rn-slash-label">{item.label}</span>
          <span className="rn-slash-hint">{item.hint}</span>
        </button>
      ))}
    </div>
  );
}
