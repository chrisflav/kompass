import { Navigate, Route, useLocation, useParams } from "react-router-dom";

import { PublicIndex } from "./site/Index";
import { PublicAktuelles, PublicBerichte } from "./site/SectionPosts";
import { PublicGruppen } from "./site/Gruppen";
import { PublicGruppeDetail } from "./site/GruppeDetail";
import { PublicFaq } from "./site/Faq";
import { PublicStundenplan } from "./site/Stundenplan";
import { PublicImpressum } from "./site/Impressum";
import { PublicSection } from "./site/Section";
import { PublicPost } from "./site/Post";

import { EchoFlow } from "./flows/Echo";
import { RegisterFlow } from "./flows/Register";
import { InvitedRegistrationFlow } from "./flows/InvitedRegistration";
import { UploadFormFlow } from "./flows/UploadForm";
import { WaitingListFlow } from "./flows/WaitingList";
import { ConfirmWaitingFlow } from "./flows/ConfirmWaiting";
import { LeaveWaitingListFlow } from "./flows/LeaveWaitingList";
import { ConfirmInvitationFlow } from "./flows/ConfirmInvitation";
import { RejectInvitationFlow } from "./flows/RejectInvitation";
import { ConfirmMailFlow } from "./flows/ConfirmMail";
import { DavConfirmationFlow } from "./flows/DavConfirmation";
import { ExcursionRegistrationFlow } from "./flows/ExcursionRegistration";
import { UnsubscribeFlow } from "./flows/Unsubscribe";
import { NotificationOptOutFlow } from "./flows/NotificationOptOut";
import { PasswordFlow } from "./flows/Password";
import { SubmitTerminFlow } from "./flows/SubmitTermin";

// Public website rendered from /api/startpage/public/* inside <PublicLayout>.
export const publicSiteRoutes = (
  <>
    <Route index element={<PublicIndex />} />
    <Route path="aktuelles" element={<PublicAktuelles />} />
    <Route path="berichte" element={<PublicBerichte />} />
    <Route path="gruppen" element={<PublicGruppen />} />
    <Route path="gruppen/faq" element={<PublicFaq />} />
    <Route path="gruppen/stundenplan" element={<PublicStundenplan />} />
    <Route path="gruppe/:name" element={<PublicGruppeDetail />} />
    <Route path="impressum" element={<PublicImpressum />} />
    <Route path="bereich/:section" element={<PublicSection />} />
    <Route path="beitrag/:section/:post" element={<PublicPost />} />
  </>
);

/** Redirects the pre-SPA Django URLs to their new SPA flow, preserving the
 *  ``?key=`` query string. Keeps old bookmarked / e-mailed links working. */
function LegacyRedirect({ to }: { to: string }) {
  const { search } = useLocation();
  return <Navigate to={`${to}${search}`} replace />;
}

// Old Django path (under /members, /newsletter, /login, /LBAlpin) → new SPA path.
const LEGACY_FLOW_PATHS: [string, string][] = [
  ["members/echo", "/echo"],
  ["members/registration", "/anmeldung"],
  ["members/register/upload", "/anmeldebogen"],
  // The old download-form step is replaced by the upload page in the SPA.
  ["members/register/download", "/anmeldebogen"],
  ["members/register", "/registrierung"],
  ["members/waitinglist/confirm", "/warteliste/bestaetigen"],
  ["members/waitinglist/leave", "/warteliste/verlassen"],
  ["members/waitinglist/invitation/confirm", "/einladung/annehmen"],
  ["members/waitinglist/invitation/reject", "/einladung/ablehnen"],
  ["members/waitinglist", "/warteliste"],
  ["members/mail/confirm", "/mail/bestaetigen"],
  ["newsletter/unsubscribe", "/abmelden"],
  // `/newsletter/` only ever redirected to the unsubscribe page.
  ["newsletter", "/abmelden"],
  ["login/register", "/passwort"],
  // The Ludwigsburg event form, `/LBAlpin/Programm`, `/LBAlpin/Programm2026` and
  // the like; the external sites linking it carry no query worth keeping.
  ["LBAlpin/*", "/termin-einreichen"],
];

/**
 * The old website's pages whose address changed: a group's page was
 * `/gruppen/<name>`, a section `/<section>` and a post `/<section>/<post>`.
 * The single-segment shapes only match what no other route claims, so an
 * unknown address now ends on the section page's "not found" instead.
 */
function LegacyGroupRedirect() {
  const { name = "" } = useParams();
  return <Navigate to={`/gruppe/${encodeURIComponent(name)}`} replace />;
}

function LegacySectionRedirect() {
  const { section = "" } = useParams();
  return <Navigate to={`/bereich/${encodeURIComponent(section)}`} replace />;
}

function LegacyPostRedirect() {
  const { section = "", post = "" } = useParams();
  return (
    <Navigate
      to={`/beitrag/${encodeURIComponent(section)}/${encodeURIComponent(post)}`}
      replace
    />
  );
}

/**
 * Every old address lived under Django's language prefix, `/de/...`: drop it
 * and let the address without it resolve (to a redirect above, or to the page
 * itself, as for `/de/aktuelles`).
 */
function LegacyLanguagePrefixRedirect() {
  const { pathname, search, hash } = useLocation();
  return <Navigate to={`${pathname.slice("/de".length) || "/"}${search}${hash}`} replace />;
}

// Both the bare path and the German locale-prefixed variant (old URLs lived
// inside Django's i18n_patterns, so real links carry a `/de/` prefix).
export const legacyRedirectRoutes = (
  <>
    {LEGACY_FLOW_PATHS.flatMap(([from, to]) => [
      <Route key={from} path={from} element={<LegacyRedirect to={to} />} />,
      <Route key={`de/${from}`} path={`de/${from}`} element={<LegacyRedirect to={to} />} />,
    ])}
    <Route path="gruppen/:name" element={<LegacyGroupRedirect />} />
    <Route path=":section" element={<LegacySectionRedirect />} />
    <Route path=":section/:post" element={<LegacyPostRedirect />} />
    <Route path="de/*" element={<LegacyLanguagePrefixRedirect />} />
  </>
);

// Standalone secret-key self-service flows (auth=None API), no site chrome.
export const publicFlowRoutes = (
  <>
    <Route path="echo" element={<EchoFlow />} />
    <Route path="registrierung" element={<RegisterFlow />} />
    <Route path="anmeldung" element={<InvitedRegistrationFlow />} />
    <Route path="anmeldebogen" element={<UploadFormFlow />} />
    <Route path="warteliste" element={<WaitingListFlow />} />
    <Route path="warteliste/bestaetigen" element={<ConfirmWaitingFlow />} />
    <Route path="warteliste/verlassen" element={<LeaveWaitingListFlow />} />
    <Route path="einladung/annehmen" element={<ConfirmInvitationFlow />} />
    <Route path="einladung/ablehnen" element={<RejectInvitationFlow />} />
    <Route path="mail/bestaetigen" element={<ConfirmMailFlow />} />
    <Route path="dav/bestaetigen" element={<DavConfirmationFlow />} />
    <Route path="freizeit/anmelden" element={<ExcursionRegistrationFlow />} />
    <Route path="abmelden" element={<UnsubscribeFlow />} />
    <Route path="benachrichtigung/abbestellen" element={<NotificationOptOutFlow />} />
    <Route path="passwort" element={<PasswordFlow />} />
    <Route path="termin-einreichen" element={<SubmitTerminFlow />} />
  </>
);
