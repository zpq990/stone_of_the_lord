/**
 * In-memory access token holder.
 *
 * The token is intentionally not persisted (no localStorage) so an XSS cannot
 * read it across page loads. A full page reload recovers the session through
 * the HttpOnly refresh cookie instead.
 *
 * This module is only imported by the client-side AuthProvider. It is kept
 * outside React state because the token is never used for rendering; using a
 * ref and passing it into the API client trips the React ref lint rules.
 */
let accessToken: string | null = null;

export function readAccessToken(): string | null {
  return accessToken;
}

export function writeAccessToken(token: string | null): void {
  accessToken = token;
}
