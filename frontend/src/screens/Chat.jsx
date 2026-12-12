/**
 * Экран чата с AI-агентом. Используется дважды: как «AI-Тренер» и
 * «AI-Нутрициолог» (persona — конфигурация из chat/personas.js).
 * У каждой персоны свои диалоги и история: persona передаётся в backend
 * (создание диалога и фильтр списка), поэтому чаты не пересекаются.
 */
import { useEffect, useRef, useState } from "react";

import { api } from "../api.js";
import { renderMarkdown } from "../lib/markdown.js";
import { formatTime } from "../lib/format.js";
import { loadJSON, saveJSON } from "../lib/storage.js";
import { usePageTitle } from "../lib/usePageTitle.js";
import { useToast } from "../ui/Toast.jsx";
import Modal from "../ui/Modal.jsx";
import { Icon, ICONS } from "../ui/Icons.jsx";

function sourceLabel(source) {
  const pages =
    source.pages ??
    (source.page !== null && source.page !== undefined
      ? String(source.page)
      : null);
  return pages ? `${source.source} · стр. ${pages}` : source.source;
}

function personaColorVars(persona) {
  return {
    background: `var(${persona.key === "trainer" ? "--trainer-soft" : "--nutri-soft"})`,
    color: `var(${persona.key === "trainer" ? "--trainer" : "--nutri"})`,
  };
}

// Реестр диалогов текущего аккаунта. Backend-сессия (cookie) общая для всех
// аккаунтов в одном браузере, поэтому список с сервера фильтруем по id, которые
// создал именно этот пользователь: до появления backend-авторизации это
// разделяет чаты разных аккаунтов на клиенте.
const REGISTRY_KEY = "chat.dialogs";

function readOwnedDialogs() {
  const ids = loadJSON(REGISTRY_KEY, []);
  return Array.isArray(ids) ? ids : [];
}

function rememberOwnedDialog(id) {
  const ids = readOwnedDialogs();
  if (!ids.includes(id)) saveJSON(REGISTRY_KEY, [id, ...ids]);
}

export default function Chat({ persona }) {
  usePageTitle(persona.screenTitle);
  const { toastSuccess, toastError } = useToast();

  const [dialogs, setDialogs] = useState([]);
  const [loadError, setLoadError] = useState(null);
  const [connection, setConnection] = useState("ok");
  const [dialogId, setDialogId] = useState(() =>
    loadJSON(`chat.${persona.key}`, null),
  );
  const [history, setHistory] = useState(null); // null = загрузка
  const [historyError, setHistoryError] = useState(null);
  const [optimistic, setOptimistic] = useState(null); // { text, at } во время ожидания ответа
  const [sending, setSending] = useState(false);
  const [input, setInput] = useState("");
  const [panelOpen, setPanelOpen] = useState(
    () => window.matchMedia("(min-width: 1101px)").matches,
  );
  const [panelTab, setPanelTab] = useState("memory");
  const [memory, setMemory] = useState([]);
  const [actions, setActions] = useState([]);
  const [panelError, setPanelError] = useState(null);
  const [editingMemoryId, setEditingMemoryId] = useState(null);
  const [modal, setModal] = useState(null); // { type: "new-dialog" } | { type: "delete-memory", item }

  const dialogIdRef = useRef(dialogId);
  const messagesBoxRef = useRef(null);
  const editTextareaRef = useRef(null);

  useEffect(() => {
    dialogIdRef.current = dialogId;
  }, [dialogId]);

  // Автопрокрутка истории вниз после обновлений.
  useEffect(() => {
    const box = messagesBoxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [history, optimistic, historyError, loadError, dialogId]);

  async function refreshDialogs() {
    try {
      const owned = new Set(readOwnedDialogs());
      const list = ((await api.listDialogs(persona.key)) ?? [])
        // Только диалоги, созданные текущим аккаунтом: общая cookie backend
        // иначе показала бы переписку всех аккаунтов браузера.
        .filter((dialog) => owned.has(dialog.id))
        // И только этой персоны — на случай backend без фильтра.
        .filter((dialog) => !dialog.persona || dialog.persona === persona.key);
      setDialogs(list);
      setLoadError(null);
      setConnection("ok");

      // Автовыбор: сохранённый диалог, иначе самый новый.
      if (!list.some((dialog) => dialog.id === dialogIdRef.current)) {
        const nextId = list[0]?.id ?? null;
        dialogIdRef.current = nextId;
        saveJSON(`chat.${persona.key}`, nextId);
        setDialogId(nextId);
      }
    } catch (error) {
      setDialogs([]);
      setLoadError(error);
      setConnection("down");
    }
  }

  async function loadMessages(id, { silent = false } = {}) {
    if (!silent) setHistory(null);

    if (!id || !readOwnedDialogs().includes(id)) {
      setHistory([]);
      setHistoryError(null);
      return;
    }

    try {
      const rows = (await api.listMessages(id)) ?? [];
      setHistory(rows);
      setHistoryError(null);
    } catch (error) {
      setHistoryError(error);
    }
  }

  async function loadPanel(id = dialogIdRef.current) {
    if (!id || !readOwnedDialogs().includes(id)) {
      setMemory([]);
      setActions([]);
      setPanelError(null);
      return;
    }

    try {
      const [memoryList, actionList] = await Promise.all([
        api.listMemory(id),
        api.listActions(id),
      ]);
      setMemory(memoryList ?? []);
      setActions(actionList ?? []);
      setPanelError(null);
    } catch (error) {
      // Панель второстепенна — ошибки загрузки показываем внутри панели.
      setMemory([]);
      setActions([]);
      setPanelError(error.message);
    }
  }

  // На узких экранах (<1101px) панель становится шторкой поверх чата:
  // если окно сузили при открытой панели — закрываем, чтобы она не перекрывала чат.
  useEffect(() => {
    const media = window.matchMedia("(min-width: 1101px)");
    const onChange = (event) => {
      if (!event.matches) setPanelOpen(false);
    };
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  // Первичная загрузка и перезагрузка при смене персоны: у тренера и
  // нутрициолога разные списки диалогов и разные сохранённые id.
  useEffect(() => {
    const saved = loadJSON(`chat.${persona.key}`, null);
    dialogIdRef.current = saved;
    setDialogId(saved);
    setDialogs([]);
    setHistory(null);
    setMemory([]);
    setActions([]);
    refreshDialogs();
  }, [persona.key]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    loadMessages(dialogId);
    loadPanel(dialogId);
    setEditingMemoryId(null);
  }, [dialogId]); // eslint-disable-line react-hooks/exhaustive-deps

  async function retryAll() {
    setHistory(null);
    setHistoryError(null);
    await refreshDialogs();
    await loadMessages(dialogIdRef.current);
    loadPanel(dialogIdRef.current);
  }

  async function createDialog(title) {
    try {
      const dialog = await api.createDialog(
        title.trim() || persona.defaultTitle,
        false,
        persona.key,
      );
      rememberOwnedDialog(dialog.id);
      dialogIdRef.current = dialog.id;
      saveJSON(`chat.${persona.key}`, dialog.id);
      setDialogId(dialog.id); // смена id вызовет загрузку истории и панели
      await refreshDialogs();
      return dialog.id;
    } catch (error) {
      toastError(error);
      return null;
    }
  }

  async function sendMessage(rawText) {
    const text = (rawText ?? input).trim();
    if (!text || sending) return;

    let id = dialogIdRef.current;
    if (!id) {
      id = await createDialog(persona.defaultTitle);
      if (!id) return;
    }

    setSending(true);
    setInput("");
    // Оптимистично показываем сообщение и индикатор ответа.
    setOptimistic({ text, at: new Date().toISOString() });

    try {
      await api.sendMessage(id, text);
      await loadMessages(id, { silent: true });
      setOptimistic(null);
    } catch (error) {
      toastError(error);
      setOptimistic(null);
      setInput(text);
      // Связь могла оборваться после успешной записи — сверяемся с сервером.
      try {
        await loadMessages(id, { silent: true });
      } catch {
        /* ошибка уже показана тостом */
      }
    } finally {
      setSending(false);
      loadPanel(id); // агент мог обновить память или предложить действие
    }
  }

  async function decide(action, decision) {
    try {
      await api.decideAction(dialogIdRef.current, action.id, decision);
      toastSuccess(
        decision === "confirm" ? "Действие подтверждено" : "Действие отклонено",
      );
    } catch (error) {
      toastError(error); // например, 409: по действию уже приняли другое решение
    }
    await loadPanel();
  }

  async function saveMemoryEdit(item, content) {
    const trimmed = content.trim();
    if (!trimmed) return;
    try {
      await api.updateMemory(dialogIdRef.current, item.id, trimmed);
      toastSuccess("Запись памяти обновлена");
      setEditingMemoryId(null);
      await loadPanel();
    } catch (error) {
      toastError(error);
    }
  }

  async function deleteMemory(item) {
    try {
      await api.deleteMemory(dialogIdRef.current, item.id);
      toastSuccess("Запись удалена");
    } catch (error) {
      toastError(error);
    }
    setModal(null);
    await loadPanel();
  }

  // ── Отрисовка сообщений ─────────────────────────────────────

  function renderMessage(message) {
    if (message.role === "user") {
      return (
        <div className="msg user" key={message.id}>
          <div className="msg-bubble">{message.content}</div>
          <span className="msg-time">{formatTime(message.created_at)}</span>
        </div>
      );
    }

    return (
      <div
        className={`msg ai${message.allowed === false ? " msg-blocked" : ""}`}
        key={message.id}
      >
        <div className="msg-time">{formatTime(message.created_at)}</div>
        {message.allowed === false && (
          <span className="agent-pill pill-warning">Вне компетенции</span>
        )}
        {/* renderMarkdown экранирует весь текст перед вставкой разметки */}
        <div
          className="msg-bubble"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }}
        />
        {message.sources?.length > 0 && (
          <div className="msg-sources">
            {message.sources.map((source, index) => (
              <span
                className="tag-type"
                title={sourceLabel(source)}
                key={index}
              >
                {"📄 "}
                {sourceLabel(source)}
              </span>
            ))}
          </div>
        )}
      </div>
    );
  }

  function renderMessages() {
    if (history === null) return <div className="spinner" />;

    if (historyError) {
      return (
        <div className="chat-empty">
          <p style={{ color: "var(--text-muted)" }}>
            История диалога недоступна: {historyError.message}
          </p>
          <button
            className="btn btn-outline"
            type="button"
            onClick={() => loadMessages(dialogIdRef.current)}
          >
            Повторить
          </button>
        </div>
      );
    }

    const rows = history.length
      ? history.map(renderMessage)
      : [
          <div className="msg ai" key="welcome">
            <div className="msg-bubble">{persona.welcome}</div>
          </div>,
        ];

    if (optimistic) {
      rows.push(
        <div className="msg user" key="optimistic-user">
          <div className="msg-bubble">{optimistic.text}</div>
          <span className="msg-time">{formatTime(optimistic.at)}</span>
        </div>,
        <div className="msg ai" data-typing="" key="optimistic-typing">
          <div className="msg-bubble typing-bubble">
            <span />
            <span />
            <span />
          </div>
        </div>,
      );
    }

    return rows;
  }

  function renderEmptyState() {
    return (
      <div className="chat-empty">
        <div className="chat-empty-icon" style={personaColorVars(persona)}>
          <Icon paths={persona.icon} size={26} />
        </div>
        <h3 style={{ fontSize: 16 }}>
          {loadError ? "Не удалось загрузить диалоги" : "Начните диалог"}
        </h3>
        <p
          style={{ fontSize: 14, color: "var(--text-muted)", lineHeight: 1.6 }}
        >
          {loadError
            ? loadError.message
            : `Задайте вопрос — ${persona.key === "trainer" ? "программа, техника, рабочие веса" : "рацион, КБЖУ, выбор блюд"}. Ответы агент даёт с опорой на базу знаний и указывает источники.`}
        </p>
        {loadError ? (
          <button className="btn btn-primary" type="button" onClick={retryAll}>
            Повторить
          </button>
        ) : (
          <button
            className="btn btn-primary"
            type="button"
            onClick={() => createDialog(persona.defaultTitle)}
          >
            Начать диалог: «{persona.defaultTitle}»
          </button>
        )}
      </div>
    );
  }

  // ── Отрисовка панели памяти и действий ──────────────────────

  function renderMemoryList() {
    if (panelError) {
      return (
        <div className="empty-state">Не удалось загрузить: {panelError}</div>
      );
    }
    if (!memory.length) {
      return (
        <div className="empty-state">
          Записей памяти пока нет. Здесь появятся факты, которые агент считает
          важными для диалога.
        </div>
      );
    }

    return memory.map((item) => {
      if (editingMemoryId === item.id) {
        return (
          <div className="memory-item memory-edit-row" key={item.id}>
            <textarea
              ref={editTextareaRef}
              className="textarea"
              rows={3}
              maxLength={1000}
              defaultValue={item.content}
            />
            <div className="form-actions">
              <button
                className="btn btn-outline btn-sm"
                type="button"
                onClick={() => setEditingMemoryId(null)}
              >
                Отмена
              </button>
              <button
                className="btn btn-primary btn-sm"
                type="button"
                onClick={() =>
                  saveMemoryEdit(item, editTextareaRef.current?.value ?? "")
                }
              >
                Сохранить
              </button>
            </div>
          </div>
        );
      }

      return (
        <div className="memory-item" key={item.id}>
          <div className="memory-text">{item.content}</div>
          <div style={{ display: "flex", alignItems: "center" }}>
            {item.is_demo && <span className="demo-tag">демо</span>}
            <div className="memory-controls">
              <button
                className="btn-icon"
                type="button"
                title="Редактировать"
                aria-label="Редактировать"
                onClick={() => setEditingMemoryId(item.id)}
              >
                <Icon paths={ICONS.pencil} />
              </button>
              <button
                className="btn-icon danger"
                type="button"
                title="Удалить"
                aria-label="Удалить"
                onClick={() => setModal({ type: "delete-memory", item })}
              >
                <Icon paths={ICONS.trash} />
              </button>
            </div>
          </div>
        </div>
      );
    });
  }

  function renderActionCard(action) {
    return (
      <div className="action-card" key={action.id}>
        <div
          style={{
            display: "flex",
            gap: 8,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          <div className="action-title">{action.title}</div>
          {action.is_demo && <span className="demo-tag">демо</span>}
        </div>
        <div className="action-desc">{action.description}</div>
        {action.status === "pending" ? (
          <div className="action-buttons">
            <button
              className="btn btn-primary btn-sm"
              type="button"
              onClick={() => decide(action, "confirm")}
            >
              <Icon paths={ICONS.check} size={13} strokeWidth={2.5} />{" "}
              Подтвердить
            </button>
            <button
              className="btn btn-danger btn-sm"
              type="button"
              onClick={() => decide(action, "reject")}
            >
              <Icon paths={ICONS.cross} size={13} strokeWidth={2.5} /> Отклонить
            </button>
          </div>
        ) : (
          <span
            className="plan-status"
            style={{
              color:
                action.status === "confirmed"
                  ? "var(--nutri)"
                  : "var(--text-light)",
            }}
          >
            {action.status === "confirmed" ? "Подтверждено" : "Отклонено"}
          </span>
        )}
      </div>
    );
  }

  function renderPanelBody() {
    if (!dialogId) {
      return (
        <div className="empty-state">
          Создайте диалог, чтобы увидеть память и действия.
        </div>
      );
    }
    if (panelTab === "memory") return renderMemoryList();
    if (panelError) {
      return (
        <div className="empty-state">Не удалось загрузить: {panelError}</div>
      );
    }
    if (!actions.length) {
      return (
        <div className="empty-state">
          Предложений действий пока нет. Когда агент предложит что-то сохранить
          или настроить, карточка появится здесь.
        </div>
      );
    }
    return actions.map(renderActionCard);
  }

  const pendingCount = actions.filter(
    (action) => action.status === "pending",
  ).length;

  return (
    <div className="screen screen-chat">
      <div className="page-header" style={{ marginBottom: 18 }}>
        <div>
          <h1 className="page-title">{persona.screenTitle}</h1>
          <p className="page-subtitle">{persona.subtitle}</p>
        </div>
      </div>

      <div className={`chat-layout${panelOpen ? " panel-open" : ""}`}>
        <div className="chat-container">
          <div className="chat-header">
            <div className="chat-persona">
              <div className="persona-icon" style={personaColorVars(persona)}>
                <Icon paths={persona.icon} size={20} />
              </div>
              <div>
                <div className="persona-name">{persona.agentName}</div>
                <div className="persona-sub">{persona.tagline}</div>
              </div>
            </div>
            <div className="chat-header-controls">
              <select
                className="select dialog-select"
                aria-label="Выбор диалога"
                value={dialogId ?? ""}
                disabled={sending || dialogs.length === 0}
                onChange={(event) => {
                  const nextId = event.target.value || null;
                  dialogIdRef.current = nextId;
                  saveJSON(`chat.${persona.key}`, nextId);
                  setDialogId(nextId);
                }}
              >
                {dialogs.length === 0 && <option value="">Нет диалогов</option>}
                {dialogs.map((dialog) => (
                  <option value={dialog.id} key={dialog.id}>
                    {dialog.title}
                  </option>
                ))}
              </select>
              <span
                className={`agent-pill ${connection === "ok" ? "pill-ok" : "pill-warning"}`}
              >
                <span className="dot" />
                {connection === "ok" ? "В сети" : "Нет связи"}
              </span>
              <button
                className="btn btn-outline btn-sm"
                type="button"
                disabled={sending}
                onClick={() => setModal({ type: "new-dialog" })}
              >
                <Icon paths={ICONS.plus} size={14} /> Новый диалог
              </button>
              <button
                className="btn-icon panel-toggle"
                type="button"
                title="Память и действия"
                aria-label="Память и действия"
                onClick={() => {
                  setPanelOpen((open) => {
                    if (open) setPanelTab("memory");
                    return !open;
                  });
                }}
              >
                <Icon paths={ICONS.panel} size={18} />
                {pendingCount > 0 && (
                  <span className="panel-badge">{pendingCount}</span>
                )}
              </button>
            </div>
          </div>

          <div className="chat-messages" ref={messagesBoxRef}>
            {dialogId || historyError || history === null
              ? renderMessages()
              : renderEmptyState()}
          </div>

          {!loadError && (
            <div className="chat-quick-prompts">
              {persona.quickPrompts.map((item) => (
                <button
                  className="chip"
                  type="button"
                  disabled={sending}
                  key={item.label}
                  onClick={() => sendMessage(item.prompt)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          )}

          <div className="chat-input-bar">
            <input
              className="chat-input"
              type="text"
              maxLength={4000}
              placeholder={persona.placeholder}
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.isComposing) sendMessage();
              }}
            />
            <button
              className="btn btn-primary"
              type="button"
              disabled={sending}
              onClick={() => sendMessage()}
            >
              Отправить
            </button>
          </div>
        </div>

        <aside className="side-panel">
          <div className="panel-tabs">
            <button
              className={`tab${panelTab === "memory" ? " active" : ""}`}
              type="button"
              onClick={() => setPanelTab("memory")}
            >
              Память
            </button>
            <button
              className={`tab${panelTab === "actions" ? " active" : ""}`}
              type="button"
              onClick={() => setPanelTab("actions")}
            >
              Действия
            </button>
            <button
              className="btn-icon panel-close"
              type="button"
              title="Закрыть панель"
              aria-label="Закрыть панель"
              onClick={() => setPanelOpen(false)}
            >
              <Icon paths={ICONS.cross} size={16} strokeWidth={2.2} />
            </button>
          </div>
          <div className="panel-body">{renderPanelBody()}</div>
        </aside>
      </div>

      {/* Затемнение под шторкой панели на узких экранах (клик закрывает). */}
      <div
        className={`panel-backdrop${panelOpen ? " visible" : ""}`}
        onClick={() => setPanelOpen(false)}
        aria-hidden="true"
      />

      {modal?.type === "new-dialog" && (
        <Modal title="Новый диалог" onClose={() => setModal(null)}>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const value =
                new FormData(event.currentTarget).get("title") ?? "";
              setModal(null);
              createDialog(String(value));
            }}
          >
            <div className="field">
              <label className="field-label" htmlFor="dialog-title">
                Название (до 120 символов)
              </label>
              <input
                className="input"
                type="text"
                name="title"
                id="dialog-title"
                maxLength={120}
                defaultValue={persona.defaultTitle}
                placeholder="Название диалога"
              />
            </div>
            <div className="form-actions">
              <button
                className="btn btn-outline"
                type="button"
                onClick={() => setModal(null)}
              >
                Отмена
              </button>
              <button className="btn btn-primary" type="submit">
                Создать
              </button>
            </div>
          </form>
        </Modal>
      )}

      {modal?.type === "delete-memory" && (
        <Modal title="Удаление записи" onClose={() => setModal(null)}>
          <div>
            <p
              style={{
                fontSize: 14,
                color: "var(--text-muted)",
                lineHeight: 1.5,
              }}
            >
              Удалить запись «{modal.item.content.slice(0, 80)}
              {modal.item.content.length > 80 ? "…" : ""}»?
            </p>
            <div className="form-actions">
              <button
                className="btn btn-outline"
                type="button"
                onClick={() => setModal(null)}
              >
                Отмена
              </button>
              <button
                className="btn btn-danger"
                type="button"
                onClick={() => deleteMemory(modal.item)}
              >
                Удалить
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
