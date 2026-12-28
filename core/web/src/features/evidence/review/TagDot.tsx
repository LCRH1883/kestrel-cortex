/** Named colours a tag can have (antd's preset names); any other stored value is a colour itself. */
const NAMED = new Set([
  "red", "volcano", "orange", "gold", "yellow", "lime", "green", "cyan", "blue", "geekblue", "purple", "magenta",
]);

/** The dot before a tag's name, in the colour saved with the tag. The name says what it is; the colour only helps. */
export function TagDot({ color }: { color?: string }) {
  const value = color && (NAMED.has(color) ? `var(--ant-${color}-6)` : color);
  return <span aria-hidden className="tag-dot" style={value ? { background: value } : undefined} />;
}
