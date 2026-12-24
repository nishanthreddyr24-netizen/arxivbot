import type { Metadata } from "next";

import { Bar, Foot } from "@/components/Bar";

import { Merge } from "./Merge";

export const metadata: Metadata = {
  title: "Combine two papers",
  description: "Put a part from one paper into another and see which assumptions collide.",
};

/** `searchParams` is a Promise in Next 16. */
export default async function MergePage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const params = await searchParams;
  const one = (key: string) => (Array.isArray(params[key]) ? params[key][0] : params[key]) ?? "";
  return (
    <>
      <Bar />
      <Merge host={one("host")} donor={one("donor")} />
      <Foot />
    </>
  );
}
