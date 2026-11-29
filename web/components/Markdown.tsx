import type { ReactNode } from "react";

function renderInline(
  text: string,
  onCitation?: (n: number) => void,
  onHighlight?: (n: number | null) => void,
  citationLabel?: (n: number) => string,
): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\)|\[\d+\])/g)
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={index}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("`") && part.endsWith("`")) {
        return (
          <code key={index} className="rounded bg-slate-800 px-1 py-0.5 font-mono text-xs">
            {part.slice(1, -1)}
          </code>
        );
      }
      const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(part);
      if (link) {
        if (/^(https?:\/\/|mailto:)/i.test(link[2])) {
          return (
            <a
              key={index}
              href={link[2]}
              target="_blank"
              rel="noreferrer noopener"
              className="text-cyan-300 underline decoration-cyan-500/50 underline-offset-2 hover:text-cyan-200"
            >
              {link[1]}
            </a>
          );
        }
        return link[1];
      }
      const citation = /^\[(\d+)\]$/.exec(part);
      if (citation && onCitation) {
        const n = Number(citation[1]);
        return (
          <button
            key={index}
            type="button"
            onClick={() => onCitation(n)}
            onMouseEnter={() => onHighlight?.(n)}
            onMouseLeave={() => onHighlight?.(null)}
            onFocus={() => onHighlight?.(n)}
            onBlur={() => onHighlight?.(null)}
            aria-label={citationLabel?.(n)}
            className="rounded bg-cyan-500/15 px-1 font-medium text-cyan-300 transition hover:bg-cyan-500/30"
          >
            {part}
          </button>
        );
      }
      return part;
    });
}

export function Markdown({
  content,
  onCitation,
  onHighlight,
  citationLabel,
}: {
  content: string;
  onCitation?: (n: number) => void;
  onHighlight?: (n: number | null) => void;
  citationLabel?: (n: number) => string;
}) {
  const blocks = content.trim().split(/\n\s*\n/);
  const inline = (text: string) => renderInline(text, onCitation, onHighlight, citationLabel);
  const isSeparator = (line: string) => /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(line);

  return (
    <div className="space-y-3">
      {blocks.map((block, blockIndex) => {
        const lines = block.split("\n").map((line) => line.trimEnd());
        const tableRows = lines.filter((line) => !isSeparator(line));

        if (
          lines.length > 1 &&
          lines.every((line) => /^\s*\|.*\|\s*$/.test(line)) &&
          lines.some(isSeparator) &&
          tableRows.length > 0
        ) {
          const cells = (line: string) =>
            line
              .replace(/^\s*\|/, "")
              .replace(/\|\s*$/, "")
              .split("|")
              .map((cell) => cell.trim());
          const head = tableRows[0] ?? "";
          const body = tableRows.slice(1);
          return (
            <div key={blockIndex} className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-slate-800/60 text-slate-300">
                  <tr>
                    {cells(head).map((cell, cellIndex) => (
                      <th key={cellIndex} className="border border-slate-800 px-2 py-1 font-medium">
                        {inline(cell)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {body.map((row, rowIndex) => (
                    <tr key={rowIndex}>
                      {cells(row).map((cell, cellIndex) => (
                        <td key={cellIndex} className="border border-slate-800 px-2 py-1 text-slate-300">
                          {inline(cell)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        if (lines.length === 1) {
          const heading = /^(#{1,6})\s+(.+)$/.exec(lines[0]);
          if (heading) {
            const title = inline(heading[2]);
            if (heading[1].length <= 3) {
              return (
                <h3 key={blockIndex} className="text-base font-semibold text-slate-100">
                  {title}
                </h3>
              );
            }
            return (
              <h4 key={blockIndex} className="text-sm font-semibold text-slate-100">
                {title}
              </h4>
            );
          }
        }

        if (lines.every((line) => /^\s*[-*]\s+/.test(line))) {
          return (
            <ul key={blockIndex} className="ml-5 list-disc space-y-1">
              {lines.map((line, lineIndex) => (
                <li key={lineIndex}>{inline(line.replace(/^\s*[-*]\s+/, ""))}</li>
              ))}
            </ul>
          );
        }

        if (lines.every((line) => /^\s*\d+\.\s+/.test(line))) {
          return (
            <ol key={blockIndex} className="ml-5 list-decimal space-y-1">
              {lines.map((line, lineIndex) => (
                <li key={lineIndex}>{inline(line.replace(/^\s*\d+\.\s+/, ""))}</li>
              ))}
            </ol>
          );
        }

        if (lines.every((line) => /^\s*>\s?/.test(line))) {
          return (
            <blockquote key={blockIndex} className="rounded-lg bg-slate-800/40 px-3 py-2 text-slate-300">
              {lines.map((line, lineIndex) => (
                <span key={lineIndex}>
                  {lineIndex > 0 && <br />}
                  {inline(line.replace(/^\s*>\s?/, ""))}
                </span>
              ))}
            </blockquote>
          );
        }

        return (
          <p key={blockIndex} className="whitespace-pre-wrap">
            {lines.map((line, lineIndex) => (
              <span key={lineIndex}>
                {lineIndex > 0 && <br />}
                {inline(line)}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}
