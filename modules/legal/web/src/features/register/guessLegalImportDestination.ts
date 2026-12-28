export function guessLegalImportDestination(name: string): "court" | undefined {
  if (/\.(pdf|docx)$/i.test(name)
      && /\b(?:notice of civil claim|response to civil claim|response to counterclaim)\b/i.test(
        name.replace(/[-_ ]+/g, " "),
      )) return "court";
}
