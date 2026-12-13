import { Route, Routes } from "react-router-dom";

import { NotFound } from "./components/Placeholder";
import { Dashboard } from "./pages/Dashboard";
import { activitiesRoutes } from "./features/activities/routes";
import { adminRoutes } from "./features/admin/routes";
import { auditRoutes } from "./features/audit/routes";
import { cmsRoutes } from "./features/cms/routes";
import { eventsRoutes } from "./features/events/routes";
import { financeRoutes } from "./features/finance/routes";
import { mailerRoutes } from "./features/mailer/routes";
import { materialRoutes } from "./features/material/routes";
import { membersRoutes } from "./features/members/routes";
import { notifyRoutes } from "./features/notify/routes";

/**
 * The authenticated administration app, everything under /kompass.
 *
 * Its own module so that routes.tsx can load it lazily: a visitor of the public
 * site never downloads the workspace, which is most of the application code.
 * The paths here are relative to `/kompass`; the guard and the frame around
 * them (`ProtectedRoute`, `AppLayout`) are mounted there, eagerly.
 */
export default function KompassRoutes() {
  return (
    <Routes>
      <Route index element={<Dashboard />} />
      {membersRoutes}
      {activitiesRoutes}
      {financeRoutes}
      {mailerRoutes}
      {materialRoutes}
      {eventsRoutes}
      {cmsRoutes}
      {adminRoutes}
      {auditRoutes}
      {notifyRoutes}
      {/* An unknown workspace path: the not-found page, inside the workspace
          frame (the frame and its sign-in check are already in place by the
          time this module knows the path is unknown). */}
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
