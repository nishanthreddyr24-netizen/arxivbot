"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

type Tick = { at: number; kind: "found" | "on" | "gap" | "made" };

/**
 * The whole paper at a glance: where evidence was found, where a question was
 * left open, and which stretch is on screen. A map for the eye and the mouse;
 * everything in it can also be reached from the lists beside it.
 */
export function Rail({ scroller, redraw }: { scroller: RefObject<HTMLElement | null>; redraw: unknown }) {
  const [ticks, setTicks] = useState<Tick[]>([]);
  const view = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    let frame = 0;
    const measure = () => {
      const top = box.getBoundingClientRect().top - box.scrollTop;
      const next = new Map<string, Tick>();
      for (const node of box.querySelectorAll<HTMLElement>("mark, [data-hole]")) {
        const at = (node.getBoundingClientRect().top - top) / box.scrollHeight;
        const kind = node.matches("[data-hole]")
          ? node.classList.contains("patched") ? "made" : "gap"
          : node.matches(".on, .now") ? "on" : "found";
        next.set(`${kind}${Math.round(at * 400)}`, { at, kind });
      }
      setTicks([...next.values()]);
      look();
    };
    const look = () => {
      if (!view.current) return;
      view.current.style.top = `${(100 * box.scrollTop) / box.scrollHeight}%`;
      view.current.style.height = `${(100 * box.clientHeight) / box.scrollHeight}%`;
    };
    const soon = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    };
    const watch = new ResizeObserver(soon);
    watch.observe(box);
    if (box.firstElementChild) watch.observe(box.firstElementChild);
    box.addEventListener("scroll", look, { passive: true });
    soon();
    return () => {
      cancelAnimationFrame(frame);
      watch.disconnect();
      box.removeEventListener("scroll", look);
    };
  }, [scroller, redraw]);

  return (
    <div
      aria-hidden
      className="rail"
      onClick={(event) => {
        const box = scroller.current;
        const own = event.currentTarget.getBoundingClientRect();
        if (box) {
          const at = (event.clientY - own.top) / own.height;
          box.scrollTo({ top: at * box.scrollHeight - box.clientHeight / 2, behavior: "smooth" });
        }
      }}
    >
      <div ref={view} className="view" />
      {ticks.map((tick, at) => (
        <i key={at} className={tick.kind} style={{ top: `${tick.at * 100}%` }} />
      ))}
    </div>
  );
}
