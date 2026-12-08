import { Navigate, Route, useParams } from "react-router-dom";

/**
 * Where a page of the old Django admin lives in the SPA.
 *
 * `list` is the SPA page for the admin's changelist; `detail` builds the page
 * of one object, and is missing where the SPA has no page per object (those
 * land on the list). Keyed by the admin's `<app_label>/<model_name>`.
 */
interface AdminTarget {
  list: string;
  detail?: (id: string) => string;
}

const under = (list: string): AdminTarget => ({
  list: `/kompass/${list}`,
  detail: (id) => `/kompass/${list}/${id}`,
});
const listOnly = (list: string): AdminTarget => ({ list: `/kompass/${list}` });

export const ADMIN_MODEL_TARGETS: Record<string, AdminTarget> = {
  "members/member": under("members"),
  "members/memberunconfirmedproxy": under("registrations"),
  "members/memberwaitinglist": under("waiters"),
  "members/group": under("groups"),
  "members/freizeit": under("excursions"),
  "members/membernotelist": under("notelists"),
  "members/klettertreff": under("klettertreff"),
  "members/activitycategory": {
    list: "/kompass/categories",
    detail: (id) => `/kompass/categories/activity/${id}`,
  },
  "members/trainingcategory": {
    list: "/kompass/categories",
    detail: (id) => `/kompass/categories/training/${id}`,
  },
  "members/membertraining": under("trainings"),
  "finance/statement": under("finance/statements"),
  // Earlier releases split the statements into one admin per status.
  "finance/statementunsubmitted": under("finance/statements"),
  "finance/statementsubmitted": under("finance/statements"),
  "finance/statementconfirmed": under("finance/statements"),
  "finance/bill": under("finance/bills"),
  "finance/transaction": under("finance/transactions"),
  "finance/ledger": under("finance/ledgers"),
  "finance/roleassignment": under("finance/roles"),
  "finance/ruleset": under("finance/rulesets"),
  "mailer/message": under("mailer/messages"),
  "mailer/emailaddress": under("mailer/addresses"),
  "mailer/maildeliverystate": listOnly("mailer/delivery-states"),
  "mailer/deliveryattempt": listOnly("mailer/delivery-attempts"),
  "startpage/post": under("cms/posts"),
  "startpage/section": under("cms/sections"),
  "startpage/faq": under("cms/faqs"),
  "startpage/link": under("cms/links"),
  "ludwigsburgalpin/termin": under("events"),
  "logindata/logindatum": under("users"),
  "logindata/authgroup": under("permission-groups"),
  "logindata/registrationpassword": listOnly("registration-passwords"),
  // The old material inventory was not carried over into the new one; its ids
  // mean nothing there.
  "material/materialpart": listOnly("material"),
  "material/materialcategory": listOnly("material"),
};

/** The SPA page for an admin URL: one object's page with `id`, else the list.
 *  Unknown models land on the start page. */
export function adminTarget(model: string, id?: string): string {
  const target = ADMIN_MODEL_TARGETS[model];
  if (!target) return "/kompass";
  return id !== undefined && target.detail ? target.detail(id) : target.list;
}

function AdminRedirect({ model }: { model?: string }) {
  const { app, name, id } = useParams();
  const key = model ?? `${app}/${name}`;
  return <Navigate to={adminTarget(key, id)} replace />;
}

/*
 * The admin was mounted at `^kompass/?` inside Django's i18n_patterns, so the
 * links in circulation carry a `/de/` prefix, and the ones `reverse()` built
 * for mails even lack the slash after `kompass` (`/de/kompassmembers/…`). All
 * three spellings lead to the same SPA page.
 */
const PREFIXES = ["kompass/", "de/kompass/", "de/kompass"];

export const legacyAdminRoutes = (
  <>
    {PREFIXES.flatMap((prefix) =>
      Object.keys(ADMIN_MODEL_TARGETS).flatMap((model) => [
        <Route
          key={`${prefix}${model}`}
          path={`${prefix}${model}`}
          element={<AdminRedirect model={model} />}
        />,
        <Route
          key={`${prefix}${model}/add`}
          path={`${prefix}${model}/add`}
          element={<AdminRedirect model={model} />}
        />,
        <Route
          key={`${prefix}${model}/:id`}
          path={`${prefix}${model}/:id`}
          element={<AdminRedirect model={model} />}
        />,
        <Route
          key={`${prefix}${model}/:id/change`}
          path={`${prefix}${model}/:id/change`}
          element={<AdminRedirect model={model} />}
        />,
      ]),
    )}
    {/* Any other object page of the admin, e.g. of a third-party app. */}
    <Route path="kompass/:app/:name/:id/change" element={<AdminRedirect />} />
    <Route path="de/kompass/:app/:name/:id/change" element={<AdminRedirect />} />
    <Route path="de/kompass/*" element={<Navigate to="/kompass" replace />} />
    {["admin/*", "de/admin/*", "jet/*", "de/jet/*"].map((path) => (
      <Route key={path} path={path} element={<Navigate to="/kompass" replace />} />
    ))}
  </>
);
