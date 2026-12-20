// The whole id is hex (or a UUID): a dated id such as `20260618_195518_1e97e822` merely starts with
// eight hex-looking digits, and its distinguishing part is the end.
const HEX_ID = /^[0-9a-f]{8}[0-9a-f-]*$/i;

/**
 * A short, recognisable form of a session id for tables where no name exists.
 *
 * UUIDs and other all-hex ids keep their first eight characters, the form people already know from Claude
 * and Codex. Any other id (`hermes-…`, `ses_…`) starts with a prefix every session
 * shares, so its distinguishing part is the end.
 */
export function shortSessionId(sessionId: string): string {
  if (sessionId.length <= 8 || HEX_ID.test(sessionId)) return sessionId.slice(0, 8);
  return sessionId.slice(-8);
}
