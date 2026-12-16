/** Экран «Главная»: суть сервиса, интеграция с ВкусВилл и переходы в чаты. */
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthContext.jsx";
import { usePageTitle } from "../lib/usePageTitle.js";
import { Icon, ICONS } from "../ui/Icons.jsx";
import Onboarding from "../components/Onboarding.jsx";

// Ключ в localStorage: знакомство пройдено — больше не показываем.
const TOUR_DONE_KEY = "aura.onboarding.done";

function featureCard(icon, iconStyle, title, text, route, navigate) {
  return (
    <div
      className="card feature-card"
      role="button"
      tabIndex={0}
      onClick={() => navigate(route)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") navigate(route);
      }}
    >
      <div className="feature-icon" style={iconStyle}>
        <Icon paths={icon} size={20} />
      </div>
      <div className="feature-title">{title}</div>
      <p className="feature-text">{text}</p>
    </div>
  );
}

export default function Home() {
  usePageTitle("Главная");
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const [bannerOpen, setBannerOpen] = useState(false);
  const [tourOpen, setTourOpen] = useState(false);

  // Авторизованному пользователю на 20 секунд показываем приглашение
  // познакомиться с сервисом; затем баннер исчезает сам.
  useEffect(() => {
    if (!isAuthenticated || localStorage.getItem(TOUR_DONE_KEY) === "true") {
      return undefined;
    }
    setBannerOpen(true);
    const timer = setTimeout(() => setBannerOpen(false), 20000);
    return () => clearTimeout(timer);
  }, [isAuthenticated]);

  function startTour() {
    setBannerOpen(false);
    setTourOpen(true);
  }

  function closeTour() {
    localStorage.setItem(TOUR_DONE_KEY, "true");
    setTourOpen(false);
  }

  return (
    <div className="screen">
      {bannerOpen && (
        <div
          className="card onboarding-banner"
          role="region"
          aria-label="Знакомство с сервисом"
        >
          <div className="onboarding-banner-icon">
            <Icon paths={ICONS.sparkle} size={22} />
          </div>
          <div className="onboarding-banner-body">
            <div className="onboarding-banner-title">Впервые здесь?</div>
            <p className="onboarding-banner-text">
              Посмотрите короткое знакомство — за 5 шагов покажем, что для чего.
            </p>
          </div>
          <div className="onboarding-banner-actions">
            <button
              className="btn btn-outline btn-sm"
              type="button"
              onClick={() => setBannerOpen(false)}
            >
              Не сейчас
            </button>
            <button
              className="btn btn-primary btn-sm"
              type="button"
              onClick={startTour}
            >
              Показать знакомство
            </button>
          </div>
          <span className="onboarding-banner-timer" aria-hidden="true" />
        </div>
      )}
      {!isAuthenticated && (
        <div className="card guest-banner">
          <div>
            <div className="guest-banner-title">Войдите, чтобы начать</div>
            <p className="guest-banner-text">
              Командный чат, тренер, нутрициолог и прогресс — после входа в
              аккаунт.
            </p>
          </div>
          <Link className="btn btn-primary" to="/login">
            Войти
          </Link>
        </div>
      )}

      <div className="hero-card">
        <div>
          <div className="hero-tag">
            <span className="dot" style={{ color: "var(--nutri)" }} />
            AI-тренер + AI-нутрициолог
          </div>
          <h1 className="hero-title">
            План тренировок, рацион и корзина ВкусВилл — за один разговор
          </h1>
          <p className="hero-desc">
            Опишите цель — AI составит совместный план и соберёт продукты в
            корзину со ссылкой на покупку.
          </p>
          <div className="hero-actions">
            <button
              className="btn btn-primary btn-lg"
              onClick={() => navigate("/combined")}
            >
              <Icon paths={ICONS.sparkle} size={18} />
              Открыть командный чат
            </button>
            <button
              className="btn btn-outline"
              onClick={() => navigate("/trainer")}
            >
              Тренировки
            </button>
            <button
              className="btn btn-outline"
              onClick={() => navigate("/nutri")}
            >
              Питание
            </button>
          </div>
        </div>
      </div>

      <div className="card vkusvill-card">
        <div className="vkusvill-icon">
          <Icon paths={ICONS.cart} size={22} />
        </div>
        <div>
          <div className="feature-title">Интеграция с ВкусВилл</div>
          <p className="feature-text">
            AI подбирает реальные продукты и граммовки, а сервис собирает
            готовую корзину — останется подтвердить и перейти по ссылке.
          </p>
        </div>
      </div>

      <div className="grid-2">
        {featureCard(
          ICONS.trainer,
          { background: "var(--trainer-soft)", color: "var(--trainer)" },
          "Тренировки",
          "Программа, техника и рабочие веса под ваше оборудование.",
          "/trainer",
          navigate,
        )}
        {featureCard(
          ICONS.nutri,
          { background: "var(--nutri-soft)", color: "var(--nutri)" },
          "Питание",
          "Рацион и баланс КБЖУ без подсчёта каждой крошки.",
          "/nutri",
          navigate,
        )}
        {featureCard(
          ICONS.chart,
          null,
          "Прогресс",
          "Журнал весов, повторов и дистанций с наглядным графиком.",
          "/progress",
          navigate,
        )}
        {featureCard(
          ICONS.user,
          null,
          "Профиль",
          "Цель, вес и ориентир КБЖУ — основа персональных планов.",
          "/profile",
          navigate,
        )}
      </div>

      {tourOpen && <Onboarding onClose={closeTour} />}
    </div>
  );
}
