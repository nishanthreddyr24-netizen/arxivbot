"use client";

import { memo, useEffect, useMemo, useRef } from "react";

import type { Block, Source, Token } from "@/lib/api";

import { Prose, TeX } from "./TeX";

/** A stretch of the authors' LaTeX that something rests on. */
export type Mark = { id: string; s: number; e: number; on: boolean };
/** A question the paper leaves open, and the offset it belongs near. */
export type Hole = { question: string; at: number; choice?: string };
export type Span = { s: number; e: number };

type Shared = {
  source: Source;
  onMark: (id: string) => void;
};

/** The mark that wins where several overlap: the lit one, then the tightest. */
function best(marks: Mark[], s: number, e: number): Mark | undefined {
  let found: Mark | undefined;
  for (const mark of marks) {
    if (mark.s >= e || mark.e <= s) continue;
    if (!found || (mark.on && !found.on) || (mark.on === found.on && mark.e - mark.s < found.e - found.s))
      found = mark;
  }
  return found;
}

function Piece({
  token,
  text,
  s,
  e,
  marks,
  focus,
  shared,
}: {
  token: Token;
  text?: string;
  s: number;
  e: number;
  marks: Mark[];
  focus: Span | null;
  shared: Shared;
}) {
  const { labels, bib, macros } = shared.source;
  let body: React.ReactNode;
  if (token.t === "m") body = <TeX tex={token.v as string} macros={macros} />;
  else if (token.t === "cite") {
    const names = (token.v as string[]).map((key) => bib[key] ?? key);
    const joined = names.join(/^\d+$/.test(names[0]) ? ", " : "; ");
    body = /^\d+$/.test(names[0]) ? `[${joined}]` : token.p ? `(${joined})` : joined;
  } else if (token.t === "ref") body = labels[token.v as string] ?? "–";
  else body = text ?? (token.v as string);

  const style = token.f ?? "";
  if (style.includes("b")) body = <strong>{body}</strong>;
  if (style.includes("i")) body = <em>{body}</em>;
  if (style.includes("c")) body = <code className="font-code text-[0.82em]">{body}</code>;
  if (style.includes("n")) body = <span className="note">{body}</span>;

  const now = focus && focus.s < e && focus.e > s;
  const mark = best(marks, s, e);
  if (!mark && !now) return body;
  return (
    <mark
      data-now={now ? "" : undefined}
      className={now ? "now" : mark?.on ? "on" : ""}
      onClick={mark ? () => shared.onMark(mark.id) : undefined}
    >
      {body}
    </mark>
  );
}

function Inline({
  tokens,
  marks,
  focus,
  shared,
}: {
  tokens: Token[];
  marks: Mark[];
  focus: Span | null;
  shared: Shared;
}) {
  return tokens.map((token, at) => {
    const common = { token, marks, focus, shared };
    if (token.t !== "x") return <Piece key={at} {...common} s={token.s} e={token.e} />;
    // Plain text is as long as its source, so it can be cut at a quote's edge.
    const cuts = new Set([token.s, token.e]);
    for (const span of focus ? [...marks, focus] : marks) {
      if (span.s > token.s && span.s < token.e) cuts.add(span.s);
      if (span.e > token.s && span.e < token.e) cuts.add(span.e);
    }
    const edges = [...cuts].sort((a, b) => a - b);
    return edges.slice(0, -1).map((s, n) => (
      <Piece
        key={`${at}.${n}`}
        {...common}
        s={s}
        e={edges[n + 1]}
        text={(token.v as string).slice(s - token.s, edges[n + 1] - token.s)}
      />
    ));
  });
}

const BlockView = memo(function View({
  block,
  marks,
  focus,
  shared,
}: {
  block: Block;
  marks: Mark[];
  focus: Span | null;
  shared: Shared;
}): React.ReactNode {
  const rest = { marks, focus, shared };
  switch (block.t) {
    case "h": {
      const Tag = block.level === 1 ? "h2" : block.level === 2 ? "h3" : "h4";
      return (
        <Tag data-s={block.s}>
          {block.n ? <span className="num">{block.n}</span> : null}
          {block.title}
        </Tag>
      );
    }
    case "p":
      return (
        <p lang="en">
          <Inline tokens={block.c} {...rest} />
        </p>
      );
    case "math": {
      const mark = best(marks, block.s, block.e);
      const now = focus && focus.s < block.e && focus.e > block.s;
      return (
        <div
          className="math"
          data-now={now ? "" : undefined}
          onClick={mark ? () => shared.onMark(mark.id) : undefined}
          style={
            mark || now
              ? {
                  background: now ? "#0a0909" : mark?.on ? "#d8cfcc" : "var(--color-mark-pale)",
                  color: now ? "#fff" : undefined,
                  cursor: "pointer",
                }
              : undefined
          }
        >
          <div className="min-w-0 flex-1 overflow-x-auto overflow-y-hidden py-1.5">
            <TeX tex={block.v} display macros={shared.source.macros} />
          </div>
          {block.n ? <span className="n">({block.n})</span> : null}
        </div>
      );
    }
    case "list": {
      const Tag = block.ordered ? "ol" : "ul";
      return (
        <Tag>
          {block.items.map((item, at) => (
            <li key={at}>
              {item.map((inner, n) => (
                <BlockView key={n} block={inner} {...rest} />
              ))}
            </li>
          ))}
        </Tag>
      );
    }
    case "table":
      return (
        <div className="overflow-x-auto">
          <table>
            <tbody>
              {block.rows.map((row, at) => (
                <tr key={at} className={at === 0 ? "border-b border-black" : ""}>
                  {row.map((cell, n) => (
                    <td key={n} colSpan={cell.span}>
                      <Inline tokens={cell.c} {...rest} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "pre":
      return <pre className="mb-4 overflow-x-auto font-code text-xs leading-relaxed">{block.v}</pre>;
    case "float":
      return (
        <figure className="float">
          {block.c.map((inner, at) => (
            <BlockView key={at} block={inner} {...rest} />
          ))}
          {!block.c.length && block.kind === "Figure" ? (
            <div className="grid h-24 place-items-center border border-dashed border-line font-ui text-xs text-soft">
              Figure {block.n} is an image. See the PDF.
            </div>
          ) : null}
          {block.caption.length ? (
            <figcaption className="mt-3">
              {block.kind} {block.n}: <Inline tokens={block.caption} {...rest} />
            </figcaption>
          ) : null}
        </figure>
      );
  }
});

const NONE: Mark[] = [];

export function Paper({
  source,
  title,
  marks,
  holes,
  focus,
  onMark,
  onHole,
}: {
  source: Source;
  title: string;
  marks: Mark[];
  holes: Hole[];
  focus: Span | null;
  onMark: (id: string) => void;
  onHole: (question: string) => void;
}) {
  const sheet = useRef<HTMLElement>(null);
  const arrived = useRef(false);
  const shared = useMemo(() => ({ source, onMark }), [source, onMark]);

  // Only the marks that touch a block, so lighting one part of the paper
  // re-renders the paragraphs it is in and leaves the rest alone.
  const near = useMemo(
    () =>
      source.blocks.map((block) => {
        const own = marks.filter((m) => m.s < block.e && m.e > block.s);
        return own.length ? own : NONE;
      }),
    [source, marks],
  );

  const placed = useMemo(() => {
    const out = new Map<number, Hole[]>();
    for (const hole of holes) {
      let at = source.blocks.findIndex((b) => b.e > hole.at);
      if (at === -1) at = source.blocks.length - 1;
      // Not between a heading and its first paragraph.
      while (source.blocks[at]?.t === "h" && at < source.blocks.length - 1) at += 1;
      out.set(at, [...(out.get(at) ?? []), hole]);
    }
    return out;
  }, [source, holes]);

  useEffect(() => {
    if (!focus) return;
    const go = (behavior: ScrollBehavior) => {
      sheet.current?.querySelector("[data-now]")?.scrollIntoView({ block: "center", behavior });
    };
    if (arrived.current) {
      go("smooth");
      return;
    }
    // On arrival the paper's fonts are still loading, and every line moves
    // when they land, so go there at once and again once they have.
    arrived.current = true;
    go("instant");
    void document.fonts.ready.then(() => go("instant"));
  }, [focus]);

  return (
    <article ref={sheet} className="paper light gutter mx-auto max-w-[760px] bg-sheet py-12 sm:py-16">
      <h1 className="mb-10 text-center text-[27px] leading-tight">{title}</h1>
      {source.blocks.map((block, at) => {
        const touched = focus && focus.s < block.e && focus.e > block.s;
        return (
          <div key={at}>
            <BlockView block={block} marks={near[at]} focus={touched ? focus : null} shared={shared} />
            {placed.get(at)?.map((hole) => (
              <button
                key={hole.question}
                type="button"
                data-hole={hole.question}
                onClick={() => onHole(hole.question)}
                className={`hole my-5 px-4 py-3 text-sm ${hole.choice ? "patched" : ""}`}
              >
                <span className="font-semibold">
                  <Prose text={hole.question} />
                </span>
                <span className="mt-0.5 block">
                  {hole.choice ? `You decided: ${hole.choice}` : "The paper doesn’t say."}
                </span>
              </button>
            ))}
          </div>
        );
      })}
    </article>
  );
}
