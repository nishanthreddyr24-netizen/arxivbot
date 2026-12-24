/** One mark for each thing looked for. Red ones were missed. */
export function Ticks({ got, fixed = 0, of }: { got: number; fixed?: number; of: number }) {
  return (
    <div aria-hidden className="ticks">
      {Array.from({ length: of }, (_, at) => (
        <i key={at} className={at < got ? "" : at < got + fixed ? "mended" : "missed"} />
      ))}
    </div>
  );
}
