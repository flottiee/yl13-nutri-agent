/**
 * Минимальный рендер ответов агента: абзацы, списки, **жирный**,
 * *курсив* и `код`. Сложный Markdown (таблицы, картинки) сознательно
 * не поддерживается — он останется обычным текстом.
 *
 * Безопасность: весь текст экранируется ДО вставки разметки,
 * поэтому HTML из ответа модели выполниться не может.
 */
import { escapeHtml } from "./format.js";

function inline(escaped) {
  return escaped
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
}

export function renderMarkdown(text) {
  const lines = escapeHtml(text).replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push(`<p>${paragraph.map(inline).join("<br>")}</p>`);
      paragraph = [];
    }
  };

  const flushList = () => {
    if (list) {
      const start = list.tag === "ol" && list.start !== 1 ? ` start="${list.start}"` : "";
      blocks.push(
        `<${list.tag}${start}>${list.items.map((item) => `<li>${inline(item)}</li>`).join("")}</${list.tag}>`,
      );
      list = null;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const bullet = line.match(/^\s*[-•*]\s+(.*)$/);
    const numbered = line.match(/^\s*(\d+)[.)]\s+(.*)$/);

    if (bullet) {
      flushParagraph();
      if (list?.tag !== "ul") { flushList(); list = { tag: "ul", items: [] }; }
      list.items.push(bullet[1]);
    } else if (numbered) {
      flushParagraph();
      if (list?.tag !== "ol") {
        flushList();
        const start = Number(numbered[1]);
        list = { tag: "ol", start: Number.isSafeInteger(start) && start > 0 ? start : 1, items: [] };
      }
      list.items.push(numbered[2]);
    } else if (line === "") {
      flushParagraph();
      flushList();
    } else if (/^#{1,6}\s+/.test(line)) {
      flushParagraph();
      flushList();
      blocks.push(`<p><strong>${inline(line.replace(/^#{1,6}\s+/, ""))}</strong></p>`);
    } else {
      flushList();
      paragraph.push(line);
    }
  }

  flushParagraph();
  flushList();
  return blocks.join("");
}
