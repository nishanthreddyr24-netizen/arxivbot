"use client";

import katex from "katex";
import { createContext, memo, useContext } from "react";

const done = new Map<string, string>();

/** Text commands papers use inside maths that KaTeX leaves out. */
const EXTRA = { "\\textsc": "\\text{#1}", "\\textsl": "\\textit{#1}", "\\mbox": "\\text{#1}", "\\xspace": "" };

/** KaTeX, remembered: a paper repeats `d_k` two hundred times. */
export function typeset(tex: string, display: boolean, macros?: Record<string, string>) {
  const key = `${display ? "D" : "I"}${tex}`;
  const hit = done.get(key);
  if (hit && !macros) return hit;
  const html = katex.renderToString(tex, {
    displayMode: display,
    throwOnError: false,
    strict: false,
    // A macro KaTeX does not know prints its own name. In the default red it
    // looks like a fault in the page; in grey it looks like what it is.
    errorColor: "#8a7f7b",
    output: "html",
    macros: { ...EXTRA, ...macros },
  });
  if (!macros) done.set(key, html);
  return html;
}

export const TeX = memo(function TeX({
  tex,
  display = false,
  macros,
}: {
  tex: string;
  display?: boolean;
  macros?: Record<string, string>;
}) {
  return <span dangerouslySetInnerHTML={{ __html: typeset(tex, display, macros) }} />;
});

/** The open paper's own commands, for a value that is written with them. */
export const Macros = createContext<Record<string, string> | undefined>(undefined);

/** A formula the extractor copied without its dollar signs. */
const bare = (text: string) =>
  /\\[A-Za-z]/.test(text) && !text.includes("$") && !/(^|\s)[a-z]{3,}\s+[a-z]{2,}(\s|$)/i.test(text);

/** Text with `$...$` in it, as the extractor writes it. */
export function Prose({ text }: { text: string }) {
  const macros = useContext(Macros);
  if (bare(text)) return <TeX tex={text} macros={macros} />;
  return (
    <>
      {text.split(/(\$[^$]+\$)/g).map((part, at) =>
        part.length > 2 && part.startsWith("$") && part.endsWith("$") ? (
          <TeX key={at} tex={part.slice(1, -1)} macros={part.includes("\\") ? macros : undefined} />
        ) : (
          part
        ),
      )}
    </>
  );
}
