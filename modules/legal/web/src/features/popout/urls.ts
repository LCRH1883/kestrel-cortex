/** The People screen with one person's details open. */
export const personUrl = (code: string, partyId: number | string) =>
  `/c/${encodeURIComponent(code)}/people?person=${encodeURIComponent(partyId)}`;
