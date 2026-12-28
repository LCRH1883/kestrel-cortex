/** Keep a filtered-out selection reachable without counting it as a match. */
export function claimSelection<T extends { local_id: string }>(claims: T[] | undefined, matches: T[], selected?: string) {
  const index = matches.findIndex(c => c.local_id === selected);
  const pinned = selected && index < 0 ? claims?.find(c => c.local_id === selected) : undefined;
  return {
    pinned,
    visible: pinned ? [pinned, ...matches] : matches,
    selectedIndex: pinned ? 0 : index,
  };
}
