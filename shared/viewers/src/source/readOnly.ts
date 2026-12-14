import { createContext, useContext } from "react";

/**
 * True when a source is open only to read (for example a linked case's copy): selecting text then offers no
 * link, comment, note, task, citation or OCR, since each of those would record something in that source's case.
 */
export const ReadOnlyContext = createContext(false);
export const useReadOnly = () => useContext(ReadOnlyContext);
