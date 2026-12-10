const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";

// Server origin without the /api/v1 suffix; used to turn server-relative asset paths into absolute URLs
export const API_ORIGIN = API_BASE.replace(/\/api\/v1\/?$/, "");

// Fast client-side cache: { url: { data: any, timestamp: number } }
const _API_CACHE = new Map<string, { data: any; timestamp: number }>();
// In-flight Promise tracker to deduplicate simultaneous identical requests
const _IN_FLIGHT_REQUESTS = new Map<string, Promise<any>>();

const DEFAULT_CACHE_TTL_MS = 60 * 1000; // 60 seconds TTL

export function invalidateApiCache(pathPrefix?: string) {
  if (!pathPrefix) {
    _API_CACHE.clear();
    return;
  }
  for (const key of _API_CACHE.keys()) {
    if (key.includes(pathPrefix)) {
      _API_CACHE.delete(key);
    }
  }
}

export function getAuthHeaders(): Record<string, string> {
  const token = localStorage.getItem("desire_token");
  const headers: Record<string, string> = {};
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

/** Live-event sockets authenticate with their first message (browsers cannot set WebSocket headers). */
export function authenticateSocket(ws: WebSocket): void {
  const send = () => ws.send(JSON.stringify({ type: "auth", token: localStorage.getItem("desire_token") || "" }));
  if (ws.readyState === WebSocket.OPEN) send();
  else ws.addEventListener("open", send, { once: true });
}

/**
 * Pass as the options of fetchApi for live / polled data (call status, active calls, stats, telemetry).
 * GET responses are otherwise cached client-side for 60s, which makes polling return stale data.
 */
export const LIVE: RequestInit = { cache: "no-store" };

export async function fetchApi<T>(path: string, options: RequestInit = {}): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  const bypassCache = options.cache === "no-store" || options.cache === "reload";
  const token = localStorage.getItem("desire_token");
  const cacheKey = `${token ? "auth_" : "anon_"}${path}`;

  // If this is a mutation (POST, PUT, DELETE, PATCH), invalidate related caches so subsequent GETs fetch fresh data
  if (method !== "GET") {
    const baseSegment = path.split("/")[1] || "";
    if (baseSegment) {
      invalidateApiCache(`/${baseSegment}`);
    } else {
      invalidateApiCache();
    }
  } else if (!bypassCache) {
    // 1. Check in-memory cache for instant return (<1ms)
    const cached = _API_CACHE.get(cacheKey);
    if (cached && (Date.now() - cached.timestamp) < DEFAULT_CACHE_TTL_MS) {
      return cached.data as T;
    }

    // 2. If identical GET request is already in-flight, return existing Promise (De-duplication)
    const existingInFlight = _IN_FLIGHT_REQUESTS.get(cacheKey);
    if (existingInFlight) {
      return existingInFlight as Promise<T>;
    }
  }

  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;

  const headers: Record<string, string> = {
    ...(isFormData ? {} : { "Content-Type": "application/json" }),
    ...(options.headers as Record<string, string> || {}),
  };

  if (isFormData) {
    delete headers["Content-Type"];
  }

  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  // Configurable timeout controller (defaults to 30s, or 120s for FormData file uploads)
  const defaultTimeout = isFormData ? 120000 : 30000;
  const timeoutMs = (options as any).timeoutMs || defaultTimeout;
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  const executeFetch = async (): Promise<T> => {
    try {
      const res = await fetch(`${API_BASE}${path}`, {
        ...options,
        signal: options.signal || controller.signal,
        headers,
      });

      let json: any;
      try {
        json = await res.json();
      } catch {
        json = { detail: `HTTP ${res.status} ${res.statusText}` };
      }
      
      if (!res.ok) {
        let errDetail = json.detail || json.error?.message || json.message;
        if (Array.isArray(errDetail)) {
          errDetail = errDetail.map((e: any) => e.msg || JSON.stringify(e)).join(", ");
        } else if (typeof errDetail === "object" && errDetail !== null) {
          errDetail = JSON.stringify(errDetail);
        }

        // Trigger global credit exhausted modal on 402 or credit limit errors
        if (res.status === 402 || (typeof errDetail === "string" && errDetail.toLowerCase().includes("credit"))) {
          if (typeof window !== "undefined") {
            window.dispatchEvent(new CustomEvent("credit-limit-exceeded", { detail: { message: errDetail } }));
          }
        }

        const apiError: Error & { status?: number } = new Error(errDetail || `API request failed with status ${res.status}`);
        apiError.status = res.status;
        throw apiError;
      }

      const resultData = (json.success !== undefined && json.data !== undefined) ? json.data : json;

      // Cache successful GET results
      if (method === "GET" && !bypassCache) {
        _API_CACHE.set(cacheKey, { data: resultData, timestamp: Date.now() });
      }

      return resultData as T;
    } catch (err: any) {
      if (err.name === "AbortError") {
        throw new Error("Network request timed out. Please check your connection.");
      }
      throw err;
    } finally {
      clearTimeout(timeoutId);
      if (method === "GET" && !bypassCache) {
        _IN_FLIGHT_REQUESTS.delete(cacheKey);
      }
    }
  };

  if (method === "GET" && !bypassCache) {
    const promise = executeFetch();
    _IN_FLIGHT_REQUESTS.set(cacheKey, promise);
    return promise;
  }

  return executeFetch();
}


