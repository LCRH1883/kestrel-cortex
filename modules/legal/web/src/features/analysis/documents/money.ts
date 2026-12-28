/** Amounts as text, never as floating numbers: "1234.5" → "1,234.50", "50.1250" → "50.125". */
export function money(amount: string): string {
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount.trim());
  if (!m) return amount;
  const cents = (m[3] ?? "").replace(/0+$/, "").padEnd(2, "0");
  return `${m[1] ? "−" : ""}${m[2].replace(/\B(?=(\d{3})+$)/g, ",")}.${cents}`;
}

/** A transaction's amount with a minus sign for money out. */
export function signed(amount: string, direction: string): string {
  return direction === "debit" && amount ? `−${money(amount)}` : money(amount);
}
