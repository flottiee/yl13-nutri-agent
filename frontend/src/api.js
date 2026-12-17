/** HTTP-клиент backend API (контракт — backend/API.md). */

let csrfToken = null;

export function setCsrfToken(token) {
  csrfToken = token;
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 30_000;

export async function request(
  path,
  { method = "GET", body, timeoutMs = DEFAULT_TIMEOUT_MS } = {},
) {
  const sessionToken = csrfToken;
  const protectedApi = path.startsWith("/api/") && path !== "/api/health";
  if (protectedApi && !sessionToken) {
    throw new ApiError(401, "Войдите через Яндекс ID");
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  let response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(sessionToken && (method !== "GET" || protectedApi)
          ? { "X-CSRF-Token": sessionToken } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (error) {
    if (controller.signal.aborted) {
      throw new ApiError(0, "Превышено время ожидания ответа сервера");
    }
    throw new ApiError(
      0,
      "Не удалось связаться с сервером.",
    );
  } finally {
    clearTimeout(timer);
  }

  let data = null;
  if (response.status !== 204) {
    try {
      data = await response.json();
    } catch {
      // Тело может быть пустым — оставляем data = null.
    }
  }

  if (protectedApi && sessionToken !== csrfToken) {
    throw new ApiError(409, "Сессия изменилась");
  }
  if (!response.ok) {
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg).join("; ")
      : typeof detail === "string"
        ? detail
        : `Ошибка ${response.status}`;
    const error = new ApiError(response.status, message);
    error.basicChallenge = response.headers.has("WWW-Authenticate");
    if (response.status === 401 && !error.basicChallenge && protectedApi) {
      setCsrfToken(null);
      window.dispatchEvent(new Event("nutri-session-expired"));
    }
    throw error;
  }

  return data;
}

export const api = {
  health: () => request("/api/health", { timeoutMs: 5000 }),
  accountData: () => request("/api/account-data"),
  importAccountData: (body) => request("/api/account-data/import", { method: "POST", body }),
  saveProfile: (body) => request("/api/account-data/profile", { method: "PUT", body }),
  addJournalEntry: (body) => request("/api/account-data/journal", { method: "PUT", body }),
  removeJournalEntry: (id) => request(`/api/account-data/journal/${id}`, { method: "DELETE" }),

  listDialogs: (persona) =>
    request(
      `/api/dialogs${persona ? `?persona=${encodeURIComponent(persona)}` : ""}`,
    ),

  createDialog: (title, demo = false, persona) =>
    request("/api/dialogs", {
      method: "POST",
      body: { title, demo, ...(persona ? { persona } : {}) },
    }),

  listMessages: (dialogId) => request(`/api/dialogs/${dialogId}/messages`),

  sendMessage: (dialogId, message) =>
    request(`/api/dialogs/${dialogId}/messages`, {
      method: "POST",
      body: {
        message,
        orchestrated: true,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      },
      timeoutMs: 45_000,
    }),

  listMemory: (dialogId) => request(`/api/dialogs/${dialogId}/memory`),

  updateMemory: (dialogId, memoryId, content) =>
    request(`/api/dialogs/${dialogId}/memory/${memoryId}`, {
      method: "PATCH",
      body: { content },
    }),

  deleteMemory: (dialogId, memoryId) =>
    request(`/api/dialogs/${dialogId}/memory/${memoryId}`, {
      method: "DELETE",
    }),

  listActions: (dialogId) => request(`/api/dialogs/${dialogId}/actions`),

  decideAction: (dialogId, actionId, decision) =>
    request(`/api/dialogs/${dialogId}/actions/${actionId}/decision`, {
      method: "PUT",
      body: { decision },
      // The basket call can take longer than the default 30 s.
      timeoutMs: 60_000,
    }),
};
