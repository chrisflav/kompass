import { useQueries } from "@tanstack/react-query";
import { useState } from "react";
import { client, unwrap } from "../../../api/http";
import { Button, ErrorState, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { PostTeaser, Prose, PublicPageHeader } from "./shared";

type SectionPostsOut = components["schemas"]["SectionPostsOut"];

/** Posts per request; the API answers newest first, a page at a time. */
export const POSTS_PAGE_SIZE = 24;

/**
 * News- / reports-style listing: a section heading plus a card per post linking
 * to its detail page. ``endpoint`` selects the aktuelles or berichte route; both
 * return the identical {@link SectionPostsOut} shape. The newest page is shown
 * first, and "Ältere Beiträge" loads the next one below it.
 */
function SectionPosts({
  endpoint,
  title,
}: {
  endpoint: "/api/startpage/public/aktuelles" | "/api/startpage/public/berichte";
  title: string;
}) {
  const [pages, setPages] = useState(1);
  const queries = useQueries({
    queries: Array.from({ length: pages }, (_, page) => ({
      queryKey: ["public", endpoint, page],
      queryFn: () =>
        unwrap(
          client.GET(endpoint, {
            params: { query: { limit: POSTS_PAGE_SIZE, offset: page * POSTS_PAGE_SIZE } },
          }),
        ),
    })),
  });
  const [first, ...older] = queries;
  const posts = queries.flatMap((query) => query.data?.posts ?? []);
  const failed = older.find((query) => query.error);
  const loading = older.some((query) => query.isLoading);

  return (
    <div>
      <QueryBoundary query={first}>
        {(data: SectionPostsOut) => (
          <>
            <PublicPageHeader title={data.section.title || title} />
            <Prose text={data.section.website_text} />
            {posts.length === 0 ? (
              <p className="muted state">Keine Beiträge vorhanden.</p>
            ) : (
              <div className="card-grid" style={{ marginTop: "1rem" }}>
                {posts.map((post) => (
                  <PostTeaser key={post.id} post={post} />
                ))}
              </div>
            )}
            {failed && <ErrorState error={failed.error} />}
            {pages * POSTS_PAGE_SIZE < data.total && !failed && (
              <p style={{ marginTop: "1rem" }}>
                <Button variant="ghost" busy={loading} onClick={() => setPages(pages + 1)}>
                  Ältere Beiträge
                </Button>
              </p>
            )}
          </>
        )}
      </QueryBoundary>
    </div>
  );
}

export function PublicAktuelles() {
  return <SectionPosts endpoint="/api/startpage/public/aktuelles" title="Aktuelles" />;
}

export function PublicBerichte() {
  return <SectionPosts endpoint="/api/startpage/public/berichte" title="Berichte" />;
}
