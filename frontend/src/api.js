/** HTTP-клиент backend API (контракт — backend/API.md). */

// В dev-режиме по умолчанию используется относительный путь: Vite проксирует
// /api на backend (см. vite.config.js) — работает на любом порту без CORS.
// Для production-сборки укажите адрес backend через VITE_API_URL (.env.local)
// либо оставьте по умолчанию http://127.0.0.1:8000 рядом с локальным backend.
const BASE_URL =
  import.meta.env.VITE_API_URL ||
  (import.meta.env.DEV ? "" : "http://127.0.0.1:8000");

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 30_000;

async function request(
  path,
  { method = "GET", body, timeoutMs = DEFAULT_TIMEOUT_MS } = {},
) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  let response;
  try {
    response = await fetch(BASE_URL + path, {
      method,
      // Сессия задаётся HttpOnly cookie `nutri_session` (см. backend/API.md),
      // поэтому cookie нужно отправлять и при cross-origin запросах.
      credentials: "include",
      headers:
        body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    });
  } catch (error) {
    if (controller.signal.aborted) {
      throw new ApiError(0, "Превышено время ожидания ответа сервера");
    }
    throw new ApiError(
      0,
      `Не удалось связаться с сервером${BASE_URL ? ` (${BASE_URL})` : ""}. Запустите backend — инструкция в README.`,
    );
  } finally {
    clearTimeout(timer);
  }

  if (response.status === 204) return null;

  let data = null;
  try {
    data = await response.json();
  } catch {
    // Тело может быть пустым — оставляем data = null.
  }

  if (!response.ok) {
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg).join("; ")
      : typeof detail === "string"
        ? detail
        : `Ошибка ${response.status}`;
    throw new ApiError(response.status, message);
  }

  return data;
}

export const api = {
  health: () => request("/api/health", { timeoutMs: 5000 }),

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
      body: { message },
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
    }),
};
