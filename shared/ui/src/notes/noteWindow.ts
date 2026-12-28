import { createContext, useContext } from "react";

/**
 * The note window: one floating window for writing a note beside whatever is open. The app supplies it
 * (core-web features/notes/NoteWindowProvider); any screen or viewer opens it through this context.
 */
export interface NoteWindowApi {
  /** Start a note. `source` is the record it is about ("claim:A2"); without it, the open screen's record is used. */
  newNote: (at: { code: string; source?: string }) => void;
  /** Open a saved note in the window. */
  openNote: (code: string, id: number) => void;
}

export const NoteWindowContext = createContext<NoteWindowApi | null>(null);
export const useNoteWindow = () => useContext(NoteWindowContext);
