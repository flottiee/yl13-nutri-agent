/** Точка входа React-приложения. */
import React from "react";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";

import "./styles/main.css";

import { AppProvider } from "./AppContext.jsx";
import { AuthProvider } from "./auth/AuthContext.jsx";
import { ToastProvider } from "./ui/Toast.jsx";
import App from "./App.jsx";

// OAuth redirects to the server root. Move the cancellation into the SPA route.
if (new URLSearchParams(window.location.search).has("login_error")) {
  sessionStorage.removeItem("nutri.login-return");
  window.history.replaceState(null, "", "/#/login?login_error=denied");
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <HashRouter>
      <AuthProvider>
        <AppProvider>
          <ToastProvider>
            <App />
          </ToastProvider>
        </AppProvider>
      </AuthProvider>
    </HashRouter>
  </React.StrictMode>,
);
