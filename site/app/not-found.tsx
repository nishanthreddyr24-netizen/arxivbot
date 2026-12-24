import Link from "next/link";

import { Bar } from "@/components/Bar";
import { Light } from "@/components/Light";

export default function NotFound() {
  return (
    <div data-stage className="stage min-h-dvh">
      <Light />
      <Bar />
      <main className="stage-body wrap">
        <div>
          <h1 className="title-1">This page was left out too</h1>
          <Link href="/app" className="btn btn-ink mt-9 !min-h-12 !px-6 !text-base">
            Choose a paper
          </Link>
        </div>
        <div data-page aria-hidden className="stage-page" />
      </main>
    </div>
  );
}
