"use client";

import { useCallback, useEffect, useState } from "react";

import type { Choice } from "./api";

export type Saved = { decisions: Choice[]; files: Record<string, string> };
const EMPTY: Saved = { decisions: [], files: {} };

/**
 * A reader's decisions and generated files, kept in this browser per paper.
 * There are no accounts, so there is nowhere else for them to be.
 */
export function useSaved(id: string) {
  const key = `lacuna:${id.replace(/v\d+$/, "")}`;
  const [saved, setSaved] = useState<Saved>(EMPTY);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(key);
      // eslint-disable-next-line react-hooks/set-state-in-effect
      if (raw) setSaved({ ...EMPTY, ...(JSON.parse(raw) as Saved) });
    } catch {
      // Private windows refuse storage. The page still works for this visit.
    }
  }, [key]);

  const update = useCallback(
    (change: (now: Saved) => Saved) =>
      setSaved((now) => {
        const next = change(now);
        try {
          localStorage.setItem(key, JSON.stringify(next));
        } catch {
          // as above
        }
        return next;
      }),
    [key],
  );

  const decide = useCallback(
    (question: string, choice: string | null) =>
      update((now) => ({
        ...now,
        decisions: [
          ...now.decisions.filter((d) => d.question !== question),
          ...(choice?.trim() ? [{ question, choice: choice.trim() }] : []),
        ],
      })),
    [update],
  );
  const keep = useCallback(
    (name: string, code: string) =>
      update((now) => ({ ...now, files: { ...now.files, [name]: code } })),
    [update],
  );
  return { ...saved, decide, keep };
}
