import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";

import { ChunkBoundary } from "./components/ChunkBoundary";
import { AppFrame, PublicLayout } from "./components/Layout";
import { NotFound } from "./components/Placeholder";
import { Spinner } from "./components/ui";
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

      {/* Authenticated administration app. */}
      <Route
        path="/kompass/*"
        element={
          <ChunkBoundary>
            {/* The fallback wears the workspace's own frame: a bare spinner
                sat in the top-left corner of an empty page, and the chrome
                then jumped in around it (taxis #682). */}
            <Suspense
              fallback={
                <AppFrame>
                  <Spinner />
                </AppFrame>
              }
            >
              <KompassRoutes />
            </Suspense>
          </ChunkBoundary>
        }
      />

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
