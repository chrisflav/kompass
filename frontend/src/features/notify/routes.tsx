import { Route } from "react-router-dom";

import { MyNotificationsPage } from "./mine";
import { RuleEditorPage, RulesList } from "./rules";

// Notifications (#28): the rules, for `notifications.manage`, edited on their
// own page (`/new` or by id); and the user's own opt-outs. The four seeded duty
// rules are shown read-only.
export const notifyRoutes = (
  <>
    <Route path="notifications/rules" element={<RulesList />} />
    <Route path="notifications/rules/:id" element={<RuleEditorPage />} />
    <Route path="notifications/mine" element={<MyNotificationsPage />} />
  </>
);
