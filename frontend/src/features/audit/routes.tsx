import { Route } from "react-router-dom";

import { ProtocolPage } from "./ProtocolPage";

/** The global audit trail, mounted at `/kompass/protokoll`. */
export const auditRoutes = <Route path="protokoll" element={<ProtocolPage />} />;
