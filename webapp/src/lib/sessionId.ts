const HEX_HEAD = /^[0-9a-f]{8}/i;

/**
 * A short, recognisable form of a session id for tables where no name exists.
 *
 * UUIDs and other hex ids keep their first eight characters, the form people already know from Claude
 * and Codex. Any other id (`hermes-…`, `ses_…`) starts with a prefix every session
 * shares, so its distinguishing part is the end.
 */
export function shortSessionId(sessionId: string): string {
  if (sessionId.length <= 8 || HEX_HEAD.test(sessionId)) return sessionId.slice(0, 8);
  return sessionId.slice(-8);
}
