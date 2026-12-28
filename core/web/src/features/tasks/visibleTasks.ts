/** The selected task has already passed the server's case and access checks. */
export function visibleTasks<T extends { id: number }>(rows: T[], selected: T | null) {
  if (selected && !rows.some(row => row.id === selected.id)) {
    return { tasks: [selected, ...rows], pinned: true };
  }
  return { tasks: rows, pinned: false };
}
