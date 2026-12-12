import { Route } from "react-router-dom";

import { EmailAddressDetailPage, EmailAddressesList } from "./addresses";
import { DeliveryAttemptsList, DeliveryStatesList } from "./delivery";
import { MessageComposePage, MessageDetailPage, MessagesList } from "./messages";
import { TemplateEditorPage, TemplatesList } from "./templates";

// Mailer surface: Nachrichten (Message) list/detail + submit action +
// attachments; E-Mail-Adressen (EmailAddress) list/detail/edit. A message is
// composed on its own page (`/new`, laid out like the detail page so the text
// gets the room and attachments go in directly); an address is created in a
// modal on its list page. Zustellstatus (MailDeliveryState) lists failing
// forwarding targets and reactivates them; Zustellprotokoll (DeliveryAttempt)
// is the read-only audit trail of forwarded copies. Vorlagen (MailTemplate) are
// edited on their own page (`/new` or by id) next to the placeholder help and a
// preview; the composer picks one.
export const mailerRoutes = (
  <>
    <Route path="mailer/messages" element={<MessagesList />} />
    <Route path="mailer/messages/new" element={<MessageComposePage />} />
    <Route path="mailer/messages/:id" element={<MessageDetailPage />} />
    <Route path="mailer/templates" element={<TemplatesList />} />
    <Route path="mailer/templates/:id" element={<TemplateEditorPage />} />
    <Route path="mailer/addresses" element={<EmailAddressesList />} />
    <Route path="mailer/addresses/:id" element={<EmailAddressDetailPage />} />
    <Route path="mailer/delivery-states" element={<DeliveryStatesList />} />
    <Route path="mailer/delivery-attempts" element={<DeliveryAttemptsList />} />
  </>
);
