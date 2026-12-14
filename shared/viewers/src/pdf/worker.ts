// pdf.js worker served by Vite from node_modules (no CDN, works offline).
import { pdfjs } from "react-pdf";

pdfjs.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();

// Decoders, colour profiles, standard fonts and character maps, served locally (see vite.config.ts).
// Without wasmUrl, pages whose text is a JBIG2 or JPEG 2000 image render as a faint background only.
const base = `${import.meta.env.BASE_URL}pdfjs/`;
export const PDF_OPTIONS = {
  wasmUrl: `${base}wasm/`,
  standardFontDataUrl: `${base}standard_fonts/`,
  cMapUrl: `${base}cmaps/`,
  cMapPacked: true,
  iccUrl: `${base}iccs/`,
} as const;
