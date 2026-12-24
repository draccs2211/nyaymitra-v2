import { lazy, Suspense, useEffect, type ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout, RouteFallback } from "./components/Layout";
import { AuthProvider, useAuth } from "./lib/auth";
import { I18nProvider, useI18n } from "./lib/i18n";
import { Invite } from "./pages/Invite";
import { Login } from "./pages/Login";
import { Workspace } from "./pages/Workspace";

// The research screen (the signed-in start page) and sign-in stay in the main bundle; every other
// page is loaded when it is first opened, so the first screen does not wait for all of them.
const Landing = lazy(() => import("./pages/Landing").then((m) => ({ default: m.Landing })));
const Legal = lazy(() => import("./pages/Legal").then((m) => ({ default: m.Legal })));
const Cases = lazy(() => import("./pages/Cases").then((m) => ({ default: m.Cases })));
const CaseDetail = lazy(() => import("./pages/CaseDetail").then((m) => ({ default: m.CaseDetail })));
const Review = lazy(() => import("./pages/Review").then((m) => ({ default: m.Review })));
const Firm = lazy(() => import("./pages/Firm").then((m) => ({ default: m.Firm })));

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
          {/* pages inside the app shell have their own Suspense (Layout), so the menu stays put */}
          <Suspense fallback={<RouteFallback />}>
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
          </Suspense>
        </BrowserRouter>
      </AuthProvider>
    </I18nProvider>
  );
}
