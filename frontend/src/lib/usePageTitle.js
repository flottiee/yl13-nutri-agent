/** Хук: заголовок вкладки браузера для текущего экрана. */
import { useEffect } from "react";

export function usePageTitle(title) {
  useEffect(() => {
    document.title = `${title} — AURA Fit`;
  }, [title]);
}
