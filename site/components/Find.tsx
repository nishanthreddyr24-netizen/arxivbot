"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

const ID = /(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?\/\d{7}(?:v\d+)?)/;

/** Where typed text leads: straight to a paper, or to a list of candidates. */
export function destination(text: string) {
  const typed = text.trim();
  const id = ID.exec(typed)?.[1];
  const bare = id && (typed === id || /arxiv|^https?:/i.test(typed));
  return bare
    ? `/app?paper=${encodeURIComponent(id)}`
    : `/app?find=${encodeURIComponent(typed)}`;
}

export function Find({ initial = "", autoFocus = false }: { initial?: string; autoFocus?: boolean }) {
  const [text, setText] = useState(initial);
  const router = useRouter();
  return (
    <form
      role="search"
      onSubmit={(event) => {
        event.preventDefault();
        if (text.trim().length > 1) router.push(destination(text));
      }}
      className="flex w-full items-stretch light bg-white p-1.5 has-[input:focus-visible]:outline-3 has-[input:focus-visible]:outline-link"
    >
      <input
        value={text}
        onChange={(event) => setText(event.target.value)}
        autoFocus={autoFocus}
        aria-label="Paper title, arXiv link or id"
        placeholder="Paper title or arXiv link"
        className="min-w-0 flex-1 bg-transparent px-3 text-lg placeholder:text-[#5e5653] !outline-none sm:px-4"
      />
      <button type="submit" className="btn btn-ink !min-h-[48px] !px-5 !text-base">
        Read it
      </button>
    </form>
  );
}
