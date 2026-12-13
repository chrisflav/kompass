import { Outlet, Navigate, useLocation } from "react-router-dom";
import { Suspense, useEffect, type ReactNode } from "react";

import { NoAccessError, useMe } from "../api/me";
import { formatKompassVersion, useSite } from "../api/site";
import { useAuth } from "../auth";
import { externalRedirect } from "./externalRedirect";
import { ChunkBoundary } from "./ChunkBoundary";
import { Button, Spinner } from "./ui";
import { SiteHeader } from "./SiteHeader";

/** Route guard: redirects to /login when there is no token, carrying the page
 *  that was asked for so the login flow can return to it. A token whose account
 *  has no Kompass access gets the {@link NoAccess} screen instead of the
 *  workspace, every request of which the API would refuse. */
export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { token } = useAuth();
  const location = useLocation();
  const me = useMe();
  if (!token) {
    const from = `${location.pathname}${location.search}`;
    return <Navigate to="/login" state={{ from }} replace />;
  }
  if (me.error instanceof NoAccessError) return <NoAccess message={me.error.message} />;
  return <>{children}</>;
}

/**
 * Signed in, but without Kompass access. Says so and offers to sign out, the one
 * thing the API still lets the account do, so another account can sign in.
 * Nothing here asks the API again, so it does not loop.
 */
function NoAccess({ message }: { message: string }) {
  const { logout } = useAuth();
  return (
    <div className="site">
      <main className="site-main">
        <h1>Kein Zugang zu Kompass</h1>
        <p role="alert">{message}</p>
        <Button onClick={() => void logout()}>Abmelden</Button>
      </main>
    </div>
  );
}

/**
 * Authenticated Kompass workspace. Shares the exact chrome + geometry of the
 * public site (one top bar, one centered content column) so moving between the
 * two is seamless; the section navigation lives in the top bar.
 */
export function AppLayout() {
  return (
    <div className="site">
      <InstanceBanner />
      <SiteHeader variant="app" />
      <main className="site-main">
        {/* Only the pages are loaded lazily: the guard and this frame are in
            the main bundle, so a signed-out visitor goes straight to /login,
            and the header (with any menu open in it) stays put while a page's
            code arrives (taxis #682). */}
        <ChunkBoundary>
          <Suspense fallback={<Spinner />}>
            <Outlet />
          </Suspense>
        </ChunkBoundary>
      </main>
      <SiteFooter />
    </div>
  );
}

/** Public-facing website — same shell as the Kompass workspace. */
export function PublicLayout() {
  const redirect = useStartpageRedirect();
  return (
    <div className="site">
      <InstanceBanner />
      <SiteHeader variant="public" />
      <main className="site-main">
        {redirect ? (
          <p className="state">
            Unsere Website findest du unter <a href={redirect}>{redirect}</a>.
          </p>
        ) : (
          <Outlet />
        )}
      </main>
      <SiteFooter />
    </div>
  );
}

/**
 * A test or development instance (`[django] instance_label`) says so in a
 * strip of its colour above everything else, so nobody edits it believing it
 * is production — or production believing it is a test. Production sets no
 * label and shows nothing.
 */
export function InstanceBanner() {
  const site = useSite();
  if (!site.instance_label) return null;
  return (
    <div className="instance-banner" style={{ background: site.instance_color }}>
      {site.instance_label} · {formatKompassVersion(site)}
    </div>
  );
}

/**
 * Where a deployment whose website lives elsewhere (`[startpage] redirect_url`)
 * sends the visitor, or `""`. As on the old site, only the imprint stays here:
 * it has to name who runs this host.
 */
function useStartpageRedirect(): string {
  const site = useSite();
  const { pathname } = useLocation();
  const target = site.redirect_url && pathname !== "/impressum" ? site.redirect_url : "";
  useEffect(() => {
    if (target) externalRedirect.replace(target);
  }, [target]);
  return target;
}

/**
 * The section and the Kompass version serving it, in one muted line at the
 * bottom of every page — what a bug report has to name.
 */
function SiteFooter() {
  const site = useSite();
  return (
    <footer className="public-footer">
      <span className="muted">
        {site.display_name} · {formatKompassVersion(site)}
      </span>
    </footer>
  );
}
