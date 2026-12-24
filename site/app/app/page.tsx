import type { Metadata } from "next";

import { Bar, Foot } from "@/components/Bar";

import { Library } from "./Library";
import { Workspace } from "./Workspace";

export const metadata: Metadata = { title: "Papers" };

/** `searchParams` is a Promise in Next 16. */
export default async function AppPage({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const params = await searchParams;
  const one = (key: string) => {
    const value = params[key];
    return (Array.isArray(value) ? value[0] : value) ?? "";
  };
  const paper = one("paper");
  if (paper) return <Workspace key={paper} paper={paper} />;
  return (
    <>
      <Bar />
      <Library key={one("find")} find={one("find")} />
      <Foot />
    </>
  );
}
