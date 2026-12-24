"use client";

import { useEffect, useState } from "react";
import type { ThemedToken } from "shiki/core";

/** Python in the page's own ink. Colour is kept for what lines mean. */
const theme = {
  name: "lacuna",
  type: "dark" as const,
  colors: { "editor.background": "#151211", "editor.foreground": "#e6dedb" },
  settings: [
    { settings: { foreground: "#e6dedb" } },
    { scope: ["comment", "string.quoted.docstring"], settings: { foreground: "#a0958f" } },
    { scope: ["keyword", "storage.type", "storage.modifier"], settings: { foreground: "#ffffff", fontStyle: "bold" } },
    { scope: ["string"], settings: { foreground: "#cbbfba" } },
    { scope: ["constant.numeric", "constant.language"], settings: { foreground: "#ffffff" } },
  ],
};

type Paint = (code: string) => ThemedToken[][];
let loading: Promise<Paint> | null = null;

function highlighter(): Promise<Paint> {
  loading ??= Promise.all([
    import("shiki/core"),
    import("shiki/engine/javascript"),
    import("shiki/langs/python.mjs"),
  ]).then(async ([core, engine, python]) => {
    const shiki = await core.createHighlighterCore({
      themes: [theme],
      langs: [python.default],
      engine: engine.createJavaScriptRegexEngine({ forgiving: true }),
    });
    return (code) => shiki.codeToTokensBase(code, { lang: "python", theme: "lacuna" });
  });
  return loading;
}

export type LineKind = "found" | "gap" | "choice" | "wrong" | "loose";

export const unfence = (code: string) =>
  code
    .split("\n")
    .filter((line) => !/^\s*```/.test(line))
    .join("\n");

export function Code({
  code,
  lines = {},
  active,
  onLine,
}: {
  code: string;
  lines?: Record<number, LineKind>;
  active?: number | null;
  onLine?: (line: number) => void;
}) {
  const [paint, setPaint] = useState<Paint | null>(null);
  useEffect(() => {
    let live = true;
    void highlighter().then((fn) => live && setPaint(() => fn));
    return () => {
      live = false;
    };
  }, []);

  const plain = code.split("\n");
  const tokens = paint?.(code);
  return (
    <div className="code w-max min-w-full py-4">
      {plain.map((text, at) => {
        const line = at + 1;
        const kind = lines[line];
        const body = (
          <>
            <span className="no" aria-hidden>
              {line}
            </span>
            <span className="tx">
              {tokens?.[at]?.length
                ? tokens[at].map((token, n) => (
                    <span
                      key={n}
                      style={{ color: token.color, fontWeight: (token.fontStyle ?? 0) & 2 ? 600 : undefined }}
                    >
                      {token.content}
                    </span>
                  ))
                : text || " "}
            </span>
          </>
        );
        const style = `row ${kind ?? ""} ${active === line ? "now" : ""}`;
        return kind && onLine ? (
          <button key={line} type="button" id={`L${line}`} className={style} onClick={() => onLine(line)}>
            {body}
          </button>
        ) : (
          <div key={line} id={`L${line}`} className={style}>
            {body}
          </div>
        );
      })}
    </div>
  );
}
