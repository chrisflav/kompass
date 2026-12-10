import { client, unwrap } from "../../../api/http";
import { useApiQuery } from "../../../api/hooks";
import { EmptyState, QueryBoundary } from "../../../components/ui";
import type { components } from "../../../api/schema";
import { Prose, PublicPageHeader, SiteContent, usePublicContent } from "./shared";

type FAQOut = components["schemas"]["FAQOut"];

/**
 * The FAQ entries; while there are none, the FAQ the deployment wrote itself
 * (the template `startpage/faq_content.html`), as on the old site.
 */
export function PublicFaq() {
  const query = useApiQuery(["public", "faqs"], () =>
    unwrap(client.GET("/api/startpage/public/faqs")),
  );
  const content = usePublicContent();

  return (
    <div>
      <PublicPageHeader title="Häufige Fragen" />
      <QueryBoundary query={query}>
        {(faqs: FAQOut[]) =>
          faqs.length === 0 ? (
            content.data?.faq.trim() ? (
              <SiteContent name="faq" />
            ) : (
              <EmptyState>Es sind noch keine Fragen hinterlegt.</EmptyState>
            )
          ) : (
            <div className="stack">
              {faqs.map((faq) => (
                <section key={faq.id}>
                  <h2 style={{ marginBottom: "0.25rem" }}>{faq.question}</h2>
                  <Prose text={faq.answer} />
                </section>
              ))}
            </div>
          )
        }
      </QueryBoundary>
    </div>
  );
}
