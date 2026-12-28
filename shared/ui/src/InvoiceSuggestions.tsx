type Field = { name: string; value: { value: string; currency?: string } };

const labels: Record<string, string> = {
  "BT-1": "Invoice number", "BT-2": "Issue date", "BT-5": "Currency", "BT-9": "Due date",
  "BT-27": "Seller", "BT-44": "Buyer", "BT-109": "Before tax", "BT-110": "Tax",
  "BT-129": "Quantity", "BT-146": "Unit price", "BT-131": "Line total",
  "BT-112": "Total", "BT-113": "Paid", "BT-115": "Balance due",
};

function label(name: string) {
  const item = name.match(/^BG-25\[(\d+)\]\/(BT-\d+)$/);
  return item ? `Item ${item[1]} · ${labels[item[2]] ?? item[2]}` : labels[name] ?? name;
}

export function InvoiceSuggestions<T extends Field>({ fields, locate, needsReview }: {
  needsReview?: (item: T) => boolean;
  fields: T[];
  locate: (item: T, index: number) => void;
}) {
  if (!fields.length) return null;
  return <details>
    <summary>{needsReview ? "Original invoice suggestions before corrections" : "Possible invoice fields"} ({fields.length})</summary>
    {needsReview && <p>These values come from the first scan. Corrections do not recalculate totals or update these suggestions.</p>}
    <p>Check each value on the original page. These suggestions do not record a payment or change the text.</p>
    <ul>{fields.map((field, i) => <li key={i}>
      <button type="button" className="quiet" onClick={() => locate(field, i)}>
        {label(field.name)} · {needsReview?.(field)
          ? <strong>Check corrected line against scan</strong>
          : <>{field.value.value} {field.value.currency}</>}
      </button>
    </li>)}</ul>
  </details>;
}
