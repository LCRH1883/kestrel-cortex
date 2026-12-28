export function PageButtons({ page, total, size, onChange, label }: { page: number; total: number; size: number; label?: string; onChange: (page: number) => void }) {
  const pages = Math.ceil(total / size);
  return pages > 1 && <div className="compact-actions" role="group" aria-label={label ? label + " pages" : "Result pages"}><button type="button" className="secondary" disabled={page <= 1} onClick={() => onChange(page - 1)}>Previous</button>
    <span>Page {page} of {pages}</span><button type="button" className="secondary" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next</button></div>;
}
