// Textarea selection offsets count UTF-16 units and collapse CRLF to LF.
// Stored anchors count Unicode code points in the original page transcription.
export function sourceSelection(text: string, start: number, end: number) {
  let units = 0;
  let position = 0;
  let from = 0;
  for (const chunk of text.matchAll(/\r\n|[\s\S]/gu)) {
    if (units >= end) break;
    const value = chunk[0];
    if (units < start) from = position + [...value].length;
    position += [...value].length;
    units += value === "\r\n" ? 1 : value.length;
  }
  return { start: from, end: position };
}

export function readerOffset(text: string, position: number) {
  return [...text].slice(0, position).join("").replace(/\r\n/g, "\n").length;
}
