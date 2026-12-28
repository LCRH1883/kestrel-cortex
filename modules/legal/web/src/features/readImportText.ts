/** Text the reviewer can edit or approve. File.text() silently replaces bad UTF-8 with U+FFFD. */
export async function readImportText(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const encoding = bytes[0] === 0xff && bytes[1] === 0xfe ? "utf-16le"
    : bytes[0] === 0xfe && bytes[1] === 0xff ? "utf-16be" : "utf-8";
  let text: string;
  try {
    text = new TextDecoder(encoding, { fatal: true }).decode(bytes);
  } catch {
    throw new Error("Some characters could not be read. Save a copy as UTF-8 and choose it again.");
  }
  if (text.includes("\0")) throw new Error("This file contains a null character. Save a copy as UTF-8.");
  return text;
}
