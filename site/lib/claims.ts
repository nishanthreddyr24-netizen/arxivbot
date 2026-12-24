import type { Component, Hyperparameter, Provenance, Source, Spec, Unknown } from "./api";

/** Everything a reading asserts, in one flat shape. */
export type Claim = {
  id: string;
  kind: "step" | "value" | "equation";
  owner: string;
  label: string;
  symbol?: string | null;
  value?: string | null;
  latex?: string;
  scope?: string | null;
  provenance: Provenance | null;
};

/** Claims about the whole model or its training belong to these. */
export const MODEL = "Whole-model settings";
export const TRAINING = "Training settings";

/** Rows of an ablation table, which describe a model other than the main one. */
const VARIANT = /\btable\b|\brow\b|variation|variant|ablat/i;
export const isVariant = (claim: Claim) => VARIANT.test(claim.scope ?? "");

/** Verified means one thing: the sentence was found in the authors' source. */
const checked = (p?: Provenance | null) => (p?.quote ? p : null);

const value = (owner: string) => (hp: Hyperparameter, at: number): Claim => ({
  id: `${owner}/value/${at}`,
  kind: "value",
  owner,
  label: hp.name,
  symbol: hp.symbol,
  value: hp.value,
  scope: hp.applies_to,
  provenance:
    hp.confidence === "stated" || hp.confidence === "derived" ? checked(hp.provenance) : null,
});

export function claimsOf(component: Component): Claim[] {
  const owner = component.name;
  return [
    ...(component.procedure ?? []).map((step, at) => ({
      id: `${owner}/step/${at}`,
      kind: "step" as const,
      owner,
      label: step.text,
      provenance: checked(step.provenance),
    })),
    ...(component.equations ?? []).map((eq, at) => ({
      id: `${owner}/equation/${at}`,
      kind: "equation" as const,
      owner,
      label: eq.description,
      latex: eq.latex,
      provenance: checked(eq.provenance),
    })),
    ...(component.hyperparameters ?? []).map(value(owner)),
  ];
}

export function allClaims(spec: Spec): Claim[] {
  return [
    ...spec.components.flatMap(claimsOf),
    ...(spec.hyperparameters ?? []).map(value(MODEL)),
    ...(spec.training?.hyperparameters ?? []).map(value(TRAINING)),
  ];
}

/**
 * Where in the paper a silence belongs.
 *
 * A gap has no location of its own, being an absence. It goes after the last
 * thing the paper says about the part it concerns, or failing that into the
 * section that was searched for an answer first.
 */
export function placeOf(gap: Unknown, spec: Spec, source: Source): number {
  const part = spec.components.find((c) => c.name === gap.applies_to);
  if (part) {
    const ends = claimsOf(part)
      .filter((c) => c.kind !== "value")
      .map((c) => c.provenance?.char_end ?? 0);
    const at = Math.max(0, ...ends) || part.provenance?.char_end;
    if (at) return at - 1;
  }
  const headings = source.blocks.flatMap((b) => (b.t === "h" ? [b] : []));
  const running = gap.phase === "run";
  const fits = running
    ? /train|optimi|regulari|schedule|hyper|implementation|experiment/i
    : /model|method|architecture|approach|implementation/i;
  // Sections that only talk about other work are searched, and never the place.
  const elsewhere = /introduction|background|related|abstract|conclusion|discussion|why/i;
  const searched = (gap.searched ?? []).flatMap((title) => headings.filter((h) => h.title === title));
  const place =
    searched.find((h) => fits.test(h.title)) ??
    headings.find((h) => fits.test(h.title)) ??
    searched.find((h) => !elsewhere.test(h.title)) ??
    headings[0];
  return place?.e ?? 0;
}
