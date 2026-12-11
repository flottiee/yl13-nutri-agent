/**
 * Всплывающие уведомления об ошибках и успехе.
 * Хук useToast() возвращает { toast, toastSuccess, toastError }.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

const SHOW_MS = 4500;
const ToastContext = createContext(null);
let nextId = 1;

export function useToast() {
  return useContext(ToastContext);
}

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);

  const remove = useCallback((id) => {
    setItems((list) => list.filter((item) => item.id !== id));
  }, []);

  const show = useCallback((message, type) => {
    const id = nextId++;
    setItems((list) => [...list, { id, message, type }]);
    setTimeout(() => remove(id), SHOW_MS);
  }, [remove]);

  const toastApi = useMemo(
    () => ({
      toast: (message) => show(message, "info"),
      toastSuccess: (message) => show(message, "success"),
      toastError: (error) =>
        show(error instanceof Error ? error.message : String(error), "error"),
    }),
    [show],
  );

  // Незапланированные ошибки не должны оставлять экран «мёртвым» без подсказки.
  useEffect(() => {
    const onUnhandled = (event) => {
      toastError(event.reason instanceof Error ? event.reason : new Error("Неизвестная ошибка"));
    };
    window.addEventListener("unhandledrejection", onUnhandled);
    return () => window.removeEventListener("unhandledrejection", onUnhandled);
  }, [toastApi]);

  return (
    <ToastContext.Provider value={toastApi}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((item) => (
          <div
            key={item.id}
            className={`toast ${item.type}`}
            role="status"
            onClick={() => remove(item.id)}
          >
            {item.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
