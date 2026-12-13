/**
 * Модальное окно (один экземпляр на экране). Закрытие: Esc, клик по фону,
 * вызов onClose(). Рендерится в #modal-root вне основного дерева.
 */
import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

export default function Modal({ title, onClose, children }) {
  const overlayRef = useRef(null);

  useEffect(() => {
    const onKeydown = (event) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeydown);
    return () => document.removeEventListener("keydown", onKeydown);
  }, [onClose]);

  useEffect(() => {
    overlayRef.current
      ?.querySelector("input, select, textarea, button")
      ?.focus();
  }, []);

  return createPortal(
    <div
      ref={overlayRef}
      className="modal-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <h2 className="modal-title">{title}</h2>
        {children}
      </div>
    </div>,
    document.getElementById("modal-root"),
  );
}
