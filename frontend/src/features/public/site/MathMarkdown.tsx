import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
// KaTeX math styling (fonts bundled by Vite, no CDN). Imported here rather than
// globally, so it travels in this chunk with the renderer that needs it.
import "katex/dist/katex.min.css";

import { MarkdownWith } from "./Markdown";

const REMARK = [remarkMath];
const REHYPE = [rehypeKatex];

/**
 * ./Markdown plus LaTeX math via KaTeX (``$…$`` inline and ``$$…$$`` display).
 *
 * A chunk of its own: KaTeX with its stylesheet and fonts is bigger than the
 * rest of the Markdown stack together, and most texts hold no math. ``Prose``
 * only asks for this one for a text with a ``$`` in it — without one,
 * ``remark-math`` finds nothing and the output is the same as ./Markdown's.
 */
export default function MathMarkdown({ text }: { text: string }) {
  return <MarkdownWith text={text} remarkPlugins={REMARK} rehypePlugins={REHYPE} />;
}
