/**
 * Граница авторизации для frontend.
 *
 * Пока backend не предоставляет эндпоинты аутентификации, учётные записи и
 * активная сессия хранятся в localStorage браузера (демонстрационный режим).
 * Когда на backend появятся маршруты (например, POST /api/auth/register,
 * POST /api/auth/login, POST /api/auth/logout, GET /api/auth/me), достаточно
 * заменить реализацию функций ниже на вызовы request() из ../api.js —
 * публичный интерфейс (register/login/logout/currentUser) не изменится.
 */

const ACCOUNTS_KEY = "aura.auth.accounts";
const SESSION_KEY = "aura.auth.session";
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export class AuthError extends Error {
  constructor(message) {
    super(message);
    this.name = "AuthError";
  }
}

function readAccounts() {
  try {
    const raw = localStorage.getItem(ACCOUNTS_KEY);
    const list = raw ? JSON.parse(raw) : [];
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

function writeAccounts(list) {
  localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(list));
}

/** Публичное представление аккаунта без пароля. */
function toUser(account) {
  return {
    id: account.id,
    name: account.name,
    email: account.email,
    createdAt: account.createdAt,
  };
}

/**
 * Не криптографический хэш (FNV-1a). Нужен только чтобы не хранить пароль
 * открытым текстом в демо-хранилище браузера. Настоящую проверку пароля
 * выполнит backend после подключения авторизации.
 */
function hashPassword(value) {
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16);
}

function startSession(account) {
  localStorage.setItem(SESSION_KEY, JSON.stringify({ userId: account.id }));
  return toUser(account);
}

export const authApi = {
  /** Текущий пользователь из сохранённой сессии или null. */
  currentUser() {
    let session;
    try {
      session = JSON.parse(localStorage.getItem(SESSION_KEY) ?? "null");
    } catch {
      session = null;
    }
    if (!session?.userId) return null;

    const account = readAccounts().find((item) => item.id === session.userId);
    if (!account) {
      localStorage.removeItem(SESSION_KEY);
      return null;
    }
    return toUser(account);
  },

  async register({ name, email, password }) {
    const normalizedName = String(name).trim();
    const normalizedEmail = String(email).trim().toLowerCase();
    if (!normalizedName) throw new AuthError("Укажите имя.");
    if (!EMAIL_RE.test(normalizedEmail))
      throw new AuthError("Введите корректный email.");
    if (String(password).length < 6) {
      throw new AuthError("Пароль должен быть не короче 6 символов.");
    }

    const accounts = readAccounts();
    if (accounts.some((item) => item.email === normalizedEmail)) {
      throw new AuthError("Аккаунт с таким email уже существует.");
    }

    const account = {
      id: crypto.randomUUID(),
      name: normalizedName,
      email: normalizedEmail,
      passwordHash: hashPassword(String(password)),
      createdAt: new Date().toISOString(),
    };
    writeAccounts([...accounts, account]);
    return startSession(account);
  },

  async login({ email, password }) {
    const normalizedEmail = String(email).trim().toLowerCase();
    const account = readAccounts().find(
      (item) => item.email === normalizedEmail,
    );
    if (!account || account.passwordHash !== hashPassword(String(password))) {
      throw new AuthError("Неверный email или пароль.");
    }
    return startSession(account);
  },

  logout() {
    localStorage.removeItem(SESSION_KEY);
  },
};
