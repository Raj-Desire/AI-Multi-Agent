import React, { createContext, useContext, useState, useEffect } from "react";
import { AuthUser } from "../types";
import { fetchApi, LIVE } from "../api-client";

// A session is only invalid when the server says so. A restarting server, a sleeping host or a dropped connection says nothing
// about the session, so the saved token is kept and the check is retried.
const SESSION_RETRY_DELAYS_MS = [1000, 2500, 5000, 9000];
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// Warn this long before the session ends (the token's own expiry is the configured session timeout)
const EXPIRY_WARNING_MS = 5 * 60 * 1000;

// Reads the expiry (ms since epoch) from the token payload. Only used for the countdown; the server still enforces expiry.
function getTokenExpiryMs(token: string | null): number | null {
  if (!token) return null;
  try {
    const payload = JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return typeof payload.exp === "number" ? payload.exp * 1000 : null;
  } catch {
    return null;
  }
}

const SessionExpiryWarning: React.FC<{
  token: string | null;
  onExtend: () => Promise<void>;
  onExpired: () => void;
}> = ({ token, onExtend, onExpired }) => {
  const [remainingMs, setRemainingMs] = useState<number | null>(null);
  const [extending, setExtending] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const expiry = getTokenExpiryMs(token);
    if (!expiry) {
      setRemainingMs(null);
      return;
    }
    setFailed(false);
    const tick = () => {
      const left = expiry - Date.now();
      if (left <= 0) {
        onExpired();
      } else {
        setRemainingMs(left);
      }
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [token]);

  if (remainingMs === null || remainingMs > EXPIRY_WARNING_MS) return null;

  const mins = Math.floor(remainingMs / 60000);
  const secs = Math.floor((remainingMs % 60000) / 1000).toString().padStart(2, "0");

  const extend = async () => {
    setExtending(true);
    setFailed(false);
    try {
      await onExtend();
    } catch {
      setFailed(true);
    } finally {
      setExtending(false);
    }
  };

  return (
    <div
      role="alert"
      style={{
        position: "fixed", top: 16, left: "50%", transform: "translateX(-50%)", zIndex: 10000,
        background: "#fff7e6", color: "#7a4b00", border: "1px solid #f0b34a", borderRadius: 8,
        padding: "10px 16px", boxShadow: "0 4px 16px rgba(0,0,0,0.2)", display: "flex", gap: 12, alignItems: "center",
      }}
    >
      <span>
        {failed
          ? "Could not extend your session. Please save your work."
          : `Your session expires in ${mins}:${secs}. Save your work or stay signed in.`}
      </span>
      <button
        onClick={extend}
        disabled={extending}
        style={{ background: "#7a4b00", color: "#fff", border: 0, borderRadius: 6, padding: "6px 12px", cursor: "pointer" }}
      >
        {extending ? "Extending..." : "Stay signed in"}
      </button>
    </div>
  );
};

interface AuthContextType {
  user: AuthUser | null;
  token: string | null;
  isLoading: boolean;
  isAdmin: boolean;
  isSuperAdmin: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  sessionError: string | null; // set when the saved session could not be checked because the server did not answer
  retrySession: () => void;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [token, setToken] = useState<string | null>(localStorage.getItem("desire_token"));
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [sessionCheck, setSessionCheck] = useState<number>(0);

  useEffect(() => {
    let cancelled = false;
    async function verifySession() {
      const savedToken = localStorage.getItem("desire_token");
      if (!savedToken) {
        setIsLoading(false);
        return;
      }
      setIsLoading(true);
      setSessionError(null);
      for (let attempt = 0; attempt <= SESSION_RETRY_DELAYS_MS.length; attempt++) {
        try {
          const userData = await fetchApi<AuthUser>("/auth/me", LIVE);
          if (!cancelled) {
            setUser(userData);
            setIsLoading(false);
          }
          return;
        } catch (err: any) {
          if (err?.status === 401 || err?.status === 403) {
            // The server answered and the token is not valid (expired or revoked): sign out for real
            localStorage.removeItem("desire_token");
            if (!cancelled) {
              setToken(null);
              setUser(null);
              setIsLoading(false);
            }
            return;
          }
          console.warn("Session check could not reach the server, will retry:", err?.message || err);
          if (attempt < SESSION_RETRY_DELAYS_MS.length) {
            await sleep(SESSION_RETRY_DELAYS_MS[attempt]);
            if (cancelled) return;
          }
        }
      }
      // Still no answer: keep the token and say so, instead of showing the sign-in page
      if (!cancelled) {
        setSessionError("The server is not responding yet.");
        setIsLoading(false);
      }
    }
    verifySession();
    return () => {
      cancelled = true;
    };
  }, [sessionCheck]);

  const retrySession = () => setSessionCheck((n) => n + 1);

  const login = async (email: string, password: string) => {
    const res = await fetchApi<{ access_token: string; user: AuthUser }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });

    localStorage.setItem("desire_token", res.access_token);
    setToken(res.access_token);
    setUser(res.user);
  };

  const logout = async () => {
    // Revoke the token on the server first so a copied token stops working, then clear it locally
    try {
      await fetchApi("/auth/logout", { method: "POST" });
    } catch {
      // Sign out locally even if the server cannot be reached
    }
    localStorage.removeItem("desire_token");
    setToken(null);
    setUser(null);
    window.location.href = "/";
  };

  const extendSession = async () => {
    const res = await fetchApi<{ access_token: string }>("/auth/refresh", { method: "POST" });
    localStorage.setItem("desire_token", res.access_token);
    setToken(res.access_token);
  };

  const expireSession = () => {
    localStorage.removeItem("desire_token");
    setToken(null);
    setUser(null);
    window.location.href = "/";
  };

  const isSuperAdmin = user?.role === "superadmin";
  const isAdmin = user?.role === "admin" || user?.role === "superadmin";

  return (
    <AuthContext.Provider value={{ user, token, isLoading, isAdmin, isSuperAdmin, login, logout, sessionError, retrySession }}>
      {children}
      {user && <SessionExpiryWarning token={token} onExtend={extendSession} onExpired={expireSession} />}
    </AuthContext.Provider>
  );
};


export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
};
