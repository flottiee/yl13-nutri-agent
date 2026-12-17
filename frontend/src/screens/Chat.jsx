/**
 * Экран тренера, нутрициолога и совместного чата.
 * Backend хранит историю и фильтрует диалоги по персоне.
 */
import { useEffect, useRef, useState } from "react";

import { api } from "../api.js";
import { useApp } from "../AppContext.jsx";
import { renderMarkdown } from "../lib/markdown.js";
import { formatTime } from "../lib/format.js";
import { loadJSON, saveJSON } from "../lib/storage.js";
import { usePageTitle } from "../lib/usePageTitle.js";
import {
  hasOnboardingProfile,
  missingOnboardingFields,
} from "../store/profile.js";
import {
  ONBOARDING_INTRO,
  ONBOARDING_REQUEST,
  parseProfileAnswer,
  describeDraft,
  missingText,
} from "../chat/profileOnboarding.js";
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

const ACTION_STATUS = {
  confirmed: "Подтверждено",
  rejected: "Отклонено",
  processing: "Выполняется",
  unknown: "Результат неизвестен",
  stale: "Предложение устарело",
};
const AGENT_LABEL = { trainer: "Тренер", nutri: "Нутрициолог" };
const BASKET_URL =
  /^https:\/\/vkusvill\.ru\/mobile\?basket&share=[0-9]+(?![\s\S])/;

export default function Chat({ persona }) {
  usePageTitle(persona.screenTitle);
  const { toastSuccess, toastError } = useToast();
  const { accountReady, profile, saveProfile, applyJournalEntry } = useApp();

  const [dialogs, setDialogs] = useState([]);
  const [loadError, setLoadError] = useState(null);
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
  const [decidingActions, setDecidingActions] = useState(new Set());
  const [panelError, setPanelError] = useState(null);
  const [editingMemoryId, setEditingMemoryId] = useState(null);
  const [modal, setModal] = useState(null); // { type: "new-dialog" } | { type: "delete-memory", item }
  const [onboardingLog, setOnboardingLog] = useState([]);
  const [onboardingDraft, setOnboardingDraft] = useState(null);
  const [onboardingStep, setOnboardingStep] = useState("ask");
  const [onboardingSkipped, setOnboardingSkipped] = useState(false);

  // Знакомство с анкетой: только в командном чате и пока профиль не заполнен.
  const onboardingActive =
    accountReady &&
    persona.key === "combined" &&
    !onboardingSkipped &&
    !hasOnboardingProfile(profile);

  const dialogIdRef = useRef(dialogId);
  const dialogRequest = useRef(0);
  const messagesBoxRef = useRef(null);
  const editTextareaRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    dialogIdRef.current = dialogId;
  }, [dialogId]);

  // Автопрокрутка истории вниз после обновлений.
  useEffect(() => {
    const box = messagesBoxRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [
    history,
    optimistic,
    historyError,
    loadError,
    dialogId,
    onboardingLog,
    onboardingStep,
  ]);

  // Поле ввода растёт по вертикали под длинный промпт (до 160px).
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input]);

  async function refreshDialogs() {
    const request = ++dialogRequest.current;
    try {
      const list = await api.listDialogs(persona.key);
      if (request !== dialogRequest.current) return;
      setDialogs(list);
      setLoadError(null);

      // Автовыбор: сохранённый диалог, иначе самый новый.
      if (!list.some((dialog) => dialog.id === dialogIdRef.current)) {
        const nextId = list[0]?.id ?? null;
        dialogIdRef.current = nextId;
        saveJSON(`chat.${persona.key}`, nextId);
        setDialogId(nextId);
      }
    } catch (error) {
      if (request !== dialogRequest.current) return;
      setDialogs([]);
      setLoadError(error);
    }
  }

  async function loadMessages(id, { silent = false } = {}) {
    if (!silent) setHistory(null);

    if (!id) {
      setHistory([]);
      setHistoryError(null);
      return;
    }

    try {
      const rows = (await api.listMessages(id)) ?? [];
      if (id !== dialogIdRef.current) return;
      setHistory(rows);
      setHistoryError(null);
    } catch (error) {
      if (id === dialogIdRef.current) setHistoryError(error);
    }
  }

  async function loadPanel(id = dialogIdRef.current) {
    if (!id) {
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
      if (id !== dialogIdRef.current) return;
      setMemory(memoryList ?? []);
      setActions(actionList ?? []);
      setPanelError(null);
    } catch (error) {
      if (id !== dialogIdRef.current) return;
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

    if (onboardingActive) {
      if (onboardingStep === "saving") return;
      setInput("");
      handleOnboardingAnswer(text);
      return;
    }

    setSending(true);
    let id = dialogIdRef.current;
    if (!id) {
      id = await createDialog(persona.defaultTitle);
      if (!id) {
        setSending(false);
        return;
      }
    }

    setInput("");
    // Оптимистично показываем сообщение и индикатор ответа.
    setOptimistic({ text, at: new Date().toISOString() });

    try {
      const exchange = await api.sendMessage(id, text);
      await loadMessages(id, { silent: true });
      setOptimistic(null);
      if (exchange.pending_action_id) {
        setPanelTab("actions");
        setPanelOpen(true);
        await loadPanel(id);
      }
    } catch (error) {
      toastError(error);
      setOptimistic(null);
      setInput(text);
      // Связь могла оборваться после успешной записи — сверяемся с сервером.
      await loadMessages(id, { silent: true });
      await loadPanel(id);
    } finally {
      setSending(false);
    }
  }

  async function decide(action, decision) {
    const id = dialogIdRef.current;
    setDecidingActions((current) => new Set(current).add(action.id));
    try {
      const updated = await api.decideAction(id, action.id, decision);
      if (updated.status === "confirmed" && updated.journal_entry) {
        applyJournalEntry(updated.journal_entry);
      }
      if (id !== dialogIdRef.current) return;
      const label = ACTION_STATUS[updated.status];
      if (updated.status === "unknown" || updated.status === "stale") {
        toastError(label);
      } else {
        toastSuccess(label);
      }
    } catch (error) {
      if (id === dialogIdRef.current) toastError(error);
    } finally {
      try {
        if (id === dialogIdRef.current) await loadPanel(id);
      } finally {
        setDecidingActions((current) => {
          const next = new Set(current);
          next.delete(action.id);
          return next;
        });
      }
    }
  }

  async function saveMemoryEdit(item, content) {
    const trimmed = content.trim();
    if (!trimmed) return;
    try {
      const result = await api.updateMemory(
        dialogIdRef.current,
        item.id,
        trimmed,
      );
      if (result.status === "pending") setPanelTab("actions");
      toastSuccess(
        result.status === "pending"
          ? "Подтвердите изменение в действиях"
          : "Запись памяти обновлена",
      );
      setEditingMemoryId(null);
      await loadPanel();
    } catch (error) {
      toastError(error);
    }
  }

  async function deleteMemory(item) {
    try {
      const result = await api.deleteMemory(dialogIdRef.current, item.id);
      if (result?.status === "pending") setPanelTab("actions");
      toastSuccess(
        result ? "Подтвердите удаление в действиях" : "Запись удалена",
      );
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
          <span className="agent-pill pill-warning">
            {message.agents?.length ? "Ответ недоступен" : "Вне компетенции"}
          </span>
        )}
        {/* renderMarkdown экранирует весь текст перед вставкой разметки */}
        <div
          className="msg-bubble"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(message.content) }}
        />
        {message.agents?.length > 0 && (
          <div className="msg-time">
            {message.agents
              .map((agent) => AGENT_LABEL[agent])
              .filter(Boolean)
              .join(" · ")}
          </div>
        )}
        {message.sources?.length > 0 && (
          <div className="msg-sources">
            {message.sources.map((source, index) =>
              source.url?.startsWith("/api/sources/") ? (
                <a
                  className="tag-type"
                  href={source.url}
                  target="_blank"
                  rel="noreferrer"
                  key={index}
                >
                  {sourceLabel(source)}
                </a>
              ) : (
                <span className="tag-type" key={index}>
                  {sourceLabel(source)}
                </span>
              ),
            )}
          </div>
        )}
      </div>
    );
  }

  function handleOnboardingAnswer(text) {
    // Дозаполняем черновик: повторный ответ не должен терять уже распознанные поля.
    const merged = { ...(onboardingDraft ?? profile) };
    const parsed = parseProfileAnswer(text, missingOnboardingFields(merged));
    for (const [key, value] of Object.entries(parsed)) {
      if (value !== null && value !== "") merged[key] = value;
    }
    const missing = missingOnboardingFields(merged);
    const stamp = () => new Date().toISOString();
    setOnboardingDraft(merged);
    setOnboardingLog((log) => [...log, { role: "user", text, at: stamp() }]);
    if (missing.length) {
      setOnboardingStep("ask");
      setOnboardingLog((log) => [
        ...log,
        {
          role: "assistant",
          text: missingText(missing.map((field) => field.label)),
          at: stamp(),
        },
      ]);
      return;
    }
    setOnboardingStep("confirm");
    setOnboardingLog((log) => [
      ...log,
      { role: "assistant", text: describeDraft(merged), at: stamp() },
    ]);
  }

  async function confirmOnboarding() {
    setOnboardingStep("saving");
    try {
      await saveProfile({ ...profile, ...onboardingDraft });
      toastSuccess("Данные сохранены в профиль");
      setOnboardingLog((log) => [
        ...log,
        {
          role: "assistant",
          text:
            "Готово! Параметры сохранены в профиль. Теперь я подберу план " +
            "тренировок и рацион точнее.",
          at: new Date().toISOString(),
        },
      ]);
      setOnboardingStep("done");
    } catch (error) {
      toastError(error);
      setOnboardingStep("confirm");
    }
  }

  function restartOnboarding() {
    setOnboardingDraft(null);
    setOnboardingLog([]);
    setOnboardingStep("ask");
  }

  function renderOnboarding() {
    return [
      <div className="msg ai" key="onboarding-intro">
        <div
          className="msg-bubble"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(ONBOARDING_INTRO) }}
        />
      </div>,
      <div className="msg ai" key="onboarding-request">
        <div
          className="msg-bubble"
          dangerouslySetInnerHTML={{
            __html: renderMarkdown(ONBOARDING_REQUEST),
          }}
        />
      </div>,
      ...onboardingLog.map((entry, index) => (
        <div
          className={`msg ${entry.role === "user" ? "user" : "ai"}`}
          key={`onboarding-${index}`}
        >
          {entry.role === "user" ? (
            <div className="msg-bubble">{entry.text}</div>
          ) : (
            <div
              className="msg-bubble"
              dangerouslySetInnerHTML={{ __html: renderMarkdown(entry.text) }}
            />
          )}
          <span className="msg-time">{formatTime(entry.at)}</span>
        </div>
      )),
      onboardingStep === "confirm" && (
        <div className="onboarding-confirm" key="onboarding-confirm">
          <button
            className="btn btn-primary"
            type="button"
            onClick={confirmOnboarding}
          >
            Сохранить в профиль
          </button>
          <button
            className="btn btn-outline"
            type="button"
            onClick={restartOnboarding}
          >
            Заполнить заново
          </button>
        </div>
      ),
      onboardingStep === "saving" && (
        <div className="spinner" key="onboarding-saving" />
      ),
      onboardingStep === "ask" && onboardingLog.length === 0 && (
        <div className="onboarding-confirm" key="onboarding-skip">
          <button
            className="btn btn-outline btn-sm"
            type="button"
            onClick={() => setOnboardingSkipped(true)}
          >
            Заполнить позже
          </button>
        </div>
      ),
    ];
  }

  function renderMessages() {
    if (onboardingActive) return renderOnboarding();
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
          {loadError ? loadError.message : persona.welcome}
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
    const isBasket = action.kind === "create_basket";
    const basketUrl =
      isBasket &&
      action.status === "confirmed" &&
      typeof action.basket_url === "string" &&
      action.basket_url.length <= 300 &&
      BASKET_URL.test(action.basket_url)
        ? action.basket_url
        : null;
    const deciding = decidingActions.has(action.id);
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
          {action.kind === "create_order" && (
            <span className="demo-tag">Симуляция</span>
          )}
        </div>
        <div className="action-desc">{action.description}</div>
        {isBasket && action.basket_items?.length > 0 && (
          <ul className="basket-items">
            {action.basket_items.map((item) => (
              <li key={item.product_id}>
                {item.name} · {item.grams} г
              </li>
            ))}
          </ul>
        )}
        {action.status === "pending" ? (
          <div className="action-buttons">
            <button
              className="btn btn-primary btn-sm"
              type="button"
              disabled={deciding}
              onClick={() => decide(action, "confirm")}
            >
              <Icon paths={ICONS.check} size={13} strokeWidth={2.5} />{" "}
              {isBasket ? "Создать корзину" : "Подтвердить"}
            </button>
            <button
              className="btn btn-danger btn-sm"
              type="button"
              disabled={deciding}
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
            {ACTION_STATUS[action.status]}
            {action.order_id && ` · квитанция ${action.order_id}`}
          </span>
        )}
        {basketUrl && (
          <div className="action-buttons">
            <a
              className="btn btn-primary btn-sm"
              href={basketUrl}
              target="_blank"
              rel="noopener noreferrer"
            >
              Открыть корзину ВкусВилла
            </a>
          </div>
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
            {onboardingActive || dialogId || historyError || history === null
              ? renderMessages()
              : renderEmptyState()}
          </div>

          {!loadError && !onboardingActive && (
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
            <textarea
              ref={inputRef}
              className="chat-input"
              rows={1}
              maxLength={4000}
              placeholder={
                onboardingActive
                  ? "Пол, возраст, рост, вес, цель, активность…"
                  : persona.placeholder
              }
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.isComposing
                ) {
                  event.preventDefault();
                  sendMessage();
                }
              }}
            />
            <button
              className="btn btn-primary"
              type="button"
              disabled={sending || (onboardingActive && onboardingStep === "saving")}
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
