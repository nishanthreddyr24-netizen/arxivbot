"use client";

import { useState } from "react";

import { TeX } from "./TeX";

/**
 * One sentence, one equation and one silence, all from section 3.2.2 of
 * arXiv:1706.03762. The paper gives h and never says whether the projections
 * have a bias, which is what the tool reports when it reads it.
 */
const BIAS = { none: ["No bias", "bias=False"], bias: ["With bias", "bias=True"] } as const;

export function Demo() {
  const [pick, setPick] = useState<keyof typeof BIAS | null>(null);
  return (
    <figure className="border border-line bg-sheet">
      <div className="paper light gutter bg-sheet pt-8">
        <p className="!mb-4 text-[1.1em] font-bold">
          <span className="num">3.2.2</span>Multi-Head Attention
        </p>
        <p className="!text-[1.12em]">
          “In this work we employ{" "}
          <span className="sweep px-0.5">
            <TeX tex="h = 8" />
          </span>{" "}
          parallel attention layers, or heads.”
        </p>
        <div className="overflow-x-auto py-1 text-[0.95em]">
          <TeX tex="\mathrm{head}_i = \mathrm{Attention}(QW_i^Q,\; KW_i^K,\; VW_i^V)" />
        </div>

        <div className={`hole on-field mt-5 py-5 ${pick ? "patched" : "punch"}`}>
          <p className="!mb-3 text-base font-bold">
            Do <TeX tex="W^Q" />, <TeX tex="W^K" /> and <TeX tex="W^V" /> have a bias?{" "}
            <span className="font-normal">{pick ? "You decided." : "The paper doesn’t say."}</span>
          </p>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Decide">
            {(Object.keys(BIAS) as (keyof typeof BIAS)[]).map((key) => (
              <button
                key={key}
                type="button"
                aria-pressed={pick === key}
                onClick={() => setPick(pick === key ? null : key)}
                className={`btn ${pick === key ? "btn-ink" : "btn-white"}`}
              >
                {BIAS[key][0]}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="code overflow-x-auto border-t border-line py-3" aria-live="polite">
        <div className="row found">
          <span className="no">1</span>
          <span className="tx">h: int = 8  # Multi-Head Attention</span>
        </div>
        <div className={`row ${pick ? "choice" : "gap"}`}>
          <span className="no">2</span>
          <span className="tx">
            {pick ? "# CHOICE: bias on the projections" : "# TODO(paper-silent): bias on the projections?"}
          </span>
        </div>
        {["W_q", "W_k", "W_v"].map((name, at) => (
          <div key={name} className={`row ${pick ? "choice" : ""}`}>
            <span className="no">{at + 3}</span>
            <span className="tx">
              {name} = nn.Linear(d_model, h * d_{name[2] === "v" ? "v" : "k"}, {pick ? BIAS[pick][1] : "bias=False"})
            </span>
          </div>
        ))}
      </div>
    </figure>
  );
}
