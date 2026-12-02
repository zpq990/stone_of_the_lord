import { readAccessToken } from "@/lib/auth/token";

import { createApiClient } from "./client";

let refreshHandler: (() => Promise<string | null>) | null = null;
let unauthorizedHandler: (() => void) | null = null;

/**
 * Browser-side singleton API client.
 *
 * The client is created at module scope so it can be created without reading
 * React refs during render. AuthProvider registers the refresh/unauthorized
 * handlers once it mounts.
 */
export const apiClient = createApiClient({
  getAccessToken: readAccessToken,
  refresh: () => (refreshHandler ? refreshHandler() : Promise.resolve(null)),
  onUnauthorized: () => unauthorizedHandler?.(),
});

export function registerAuthHandlers(handlers: {
  refresh: () => Promise<string | null>;
  onUnauthorized: () => void;
}): void {
  refreshHandler = handlers.refresh;
  unauthorizedHandler = handlers.onUnauthorized;
}

export function clearAuthHandlers(): void {
  refreshHandler = null;
  unauthorizedHandler = null;
}
