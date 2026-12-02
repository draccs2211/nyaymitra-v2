import { useEffect, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import { AuthProvider, useAuth } from "./lib/auth";
import { I18nProvider, useI18n } from "./lib/i18n";
import { CaseDetail } from "./pages/CaseDetail";
import { Cases } from "./pages/Cases";
import { Firm } from "./pages/Firm";
import { Invite } from "./pages/Invite";
import { Landing } from "./pages/Landing";
import { Legal } from "./pages/Legal";
import { Login } from "./pages/Login";
import { Review } from "./pages/Review";
import { Workspace } from "./pages/Workspace";

/** Signed in: the app. Signed out: the home page at "/", sign-in everywhere else. */
function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const { t } = useI18n();
  const { pathname } = useLocation();
  if (loading) return <p className="muted pad">{t.loading}</p>;
  if (user) return <>{children}</>;
  return pathname === "/" ? <Landing /> : <Navigate to="/login" replace />;
}

function DocumentLang() {
  const { lang } = useI18n();
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  return null;
}

export function App() {
  return (
    <I18nProvider>
      <DocumentLang />
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/invite" element={<Invite />} />
            <Route path="/privacy" element={<Legal doc="privacy" />} />
            <Route path="/terms" element={<Legal doc="terms" />} />
            <Route element={<RequireAuth><Layout /></RequireAuth>}>
              <Route index element={<Workspace />} />
              <Route path="cases" element={<Cases />} />
              <Route path="cases/:id" element={<CaseDetail />} />
              <Route path="review" element={<Review />} />
              <Route path="firm" element={<Firm />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </I18nProvider>
  );
}
