import "./search.css";

/** How to combine words: AND, OR, NOT, brackets, phrases, word* and "a b"~5 (search.operators.boolean on the server). */
export function SearchOperatorHelp({ className = "" }: { className?: string }) {
  return (
    <span className={`srch-ops ${className}`.trim()}>
      Combine words with <kbd>AND</kbd>, <kbd>OR</kbd>, <kbd>NOT</kbd> and <kbd>( )</kbd>. Use <kbd>"exact phrase"</kbd>,{" "}
      <kbd>deliver*</kbd> for any ending, and <kbd>"late delivery"~5</kbd> for words within 5 of each other.{" "}
      Narrow with filters such as <kbd>person:"Example Company"</kbd> or <kbd>date:2025-03</kbd>; the search screen lists
      them all. Messages and files also take <kbd>thread:</kbd>, <kbd>messageid:</kbd>, <kbd>tag:</kbd>,{" "}
      <kbd>production:</kbd> and <kbd>bates:</kbd>.
    </span>
  );
}
