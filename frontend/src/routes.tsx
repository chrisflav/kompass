import { lazy } from "react";
import { Route, Routes } from "react-router-dom";

import { AppLayout, ProtectedRoute, PublicLayout } from "./components/Layout";
import { NotFound } from "./components/Placeholder";
import { AuthCallback, Login } from "./pages/Login";
import {
  legacyRedirectRoutes,
  publicFlowRoutes,
  publicSiteRoutes,
} from "./features/public/routes";
import { legacyAdminRoutes } from "./features/public/legacyAdminRoutes";

// The workspace is most of the code and none of the public site's, so it is
// fetched only once someone opens it.
const KompassRoutes = lazy(() => import("./kompassRoutes"));

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/callback" element={<AuthCallback />} />

      {/* Authenticated administration app. The guard and the frame come with
          the main bundle; only the workspace's pages are fetched lazily,
          inside the frame's <main>. */}
      <Route
        path="/kompass"
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        {/* The bare "/kompass" is the index, not a match of "*". */}
        <Route index element={<KompassRoutes />} />
        <Route path="*" element={<KompassRoutes />} />
      </Route>

      {/* Redirects from the old Django URLs to the new SPA flows. */}
      {legacyRedirectRoutes}

      {/* Redirects from the pages of the old Django admin to their SPA pages. */}
      {legacyAdminRoutes}

      {/* Standalone public secret-key flows (no site chrome). */}
      {publicFlowRoutes}

      {/* Public website. */}
      <Route path="/" element={<PublicLayout />}>
        {publicSiteRoutes}
      </Route>

      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
