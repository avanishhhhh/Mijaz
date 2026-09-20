/**
 * frontend/src/lib/api.ts
 *
 * Central API client for connecting Next.js frontend to Python FastAPI Gateway on port 8000.
 */

export const API_BASE = "http://localhost:8000/api";

export async function fetchApi<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${endpoint}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options?.headers || {}),
    },
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`API Error [${res.status}]: ${errText}`);
  }

  return res.json();
}
