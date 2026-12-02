"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";

import type { LoginResponse, UserInfo } from "@/lib/api/aliases";
import { API_BASE_URL, type ApiClient } from "@/lib/api/client";
import {
  apiClient,
  clearAuthHandlers,
  registerAuthHandlers,
} from "@/lib/api/client-instance";
import { writeAccessToken } from "@/lib/auth/token";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  status: AuthStatus;
  user: UserInfo | null;
  client: ApiClient;
  login: (username: string, password: string) => Promise<LoginResponse>;
  logout: () => Promise<void>;
  refresh: () => Promise<string | null>;
  changePassword: (oldPassword: string, newPassword: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<UserInfo | null>(null);
  const refreshPromiseRef = useRef<Promise<string | null> | null>(null);

  const requestRefresh = useCallback(async (): Promise<LoginResponse | null> => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
        method: "POST",
        credentials: "include",
        cache: "no-store",
      });
      if (!response.ok) return null;
      return (await response.json()) as LoginResponse;
    } catch {
      return null;
    }
  }, []);

  const refresh = useCallback(async (): Promise<string | null> => {
    if (!refreshPromiseRef.current) {
      refreshPromiseRef.current = (async () => {
        const result = await requestRefresh();
        if (result) {
          writeAccessToken(result.accessToken);
          setUser(result.user);
          setStatus("authenticated");
          return result.accessToken;
        }
        writeAccessToken(null);
        setUser(null);
        setStatus("unauthenticated");
        return null;
      })().finally(() => {
        refreshPromiseRef.current = null;
      });
    }
    return refreshPromiseRef.current;
  }, [requestRefresh]);

  const clearSession = useCallback(() => {
    writeAccessToken(null);
    setUser(null);
    setStatus("unauthenticated");
  }, []);

  const client = apiClient;

  useEffect(() => {
    registerAuthHandlers({
      refresh,
      onUnauthorized: () => {
        clearSession();
        router.replace("/login");
      },
    });
    return clearAuthHandlers;
  }, [clearSession, refresh, router]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (username: string, password: string) => {
      const result = await client.request<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        body: { username, password },
        auth: false,
      });
      writeAccessToken(result.accessToken);
      setUser(result.user);
      setStatus("authenticated");
      return result;
    },
    [client],
  );

  const logout = useCallback(async () => {
    try {
      await client.request<void>("/api/v1/auth/logout", {
        method: "POST",
        auth: false,
      });
    } catch {
      // The local session is cleared even if the logout request fails.
    }
    clearSession();
    router.replace("/login");
  }, [clearSession, client, router]);

  const changePassword = useCallback(
    async (oldPassword: string, newPassword: string) => {
      await client.request<void>("/api/v1/auth/change-password", {
        method: "POST",
        body: { oldPassword, newPassword },
      });
      await logout();
    },
    [client, logout],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, client, login, logout, refresh, changePassword }),
    [status, user, client, login, logout, refresh, changePassword],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return value;
}
