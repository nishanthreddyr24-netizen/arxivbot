import Link from "next/link";

import { Bar } from "@/components/Bar";

export default function NotFound() {
  return (
    <div className="on-field min-h-dvh bg-field text-white">
      <Bar on="field" />
      <main className="mx-auto max-w-[1760px] px-5 py-16 sm:px-8">
        <h1 className="shout">Nothing here.</h1>
        <p className="mt-6 max-w-[44ch] text-xl">This page doesn’t exist. The papers do.</p>
        <Link href="/app" className="btn btn-white mt-8 !min-h-12 !px-6 !text-base">
          Choose a paper
        </Link>
      </main>
    </div>
  );
}
