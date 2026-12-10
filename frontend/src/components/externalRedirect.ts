/**
 * Leaving the app for another site, replacing the current history entry.
 *
 * An object rather than a bare call, so a test can watch it: jsdom does not
 * navigate, and `window.location` cannot be spied on.
 */
export const externalRedirect = {
  replace(url: string): void {
    window.location.replace(url);
  },
};
