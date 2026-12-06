import { Outlet, Navigate, useLocation } from "react-router-dom";
import type { ReactNode } from "react";

import { NoAccessError, useMe } from "../api/me";
import { formatKompassVersion, useSite } from "../api/site";
import { useAuth } from "../auth";
import { Button } from "./ui";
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
export function NoAccess({ message }: { message: string }) {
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
      <SiteHeader variant="app" />
      <main className="site-main">
        <Outlet />
      </main>
      <SiteFooter />
    </div>
  );
}

/** Public-facing website — same shell as the Kompass workspace. */
export function PublicLayout() {
  return (
    <div className="site">
      <SiteHeader variant="public" />
      <main className="site-main">
        <Outlet />
      </main>
      <SiteFooter />
    </div>
  );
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
