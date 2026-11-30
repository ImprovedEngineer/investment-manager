import { Fragment } from "react";
import type { SourceReference } from "@/types";

function publicLink(value: string | undefined): string | null {
  try {
    const url = new URL(value || "");
    return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

export function SourceText({ text, sources = [] }: { text: string; sources?: SourceReference[] }) {
  const registry = new Map(sources.map((source) => [source.source_id, source.source_url]));
  const pattern = /\[([^\]\n]{1,100})\]\((https?:\/\/[^\s)]+)\)|\[?(s_[a-f0-9]{16})\]?/g;
  const parts = [];
  let offset = 0;
  for (const match of text.matchAll(pattern)) {
    const start = match.index!;
    if (start > offset) parts.push(<Fragment key={`text-${offset}`}>{text.slice(offset, start)}</Fragment>);
    const href = publicLink(match[3] ? registry.get(match[3]) : match[2]);
    parts.push(href
      ? <a key={`source-${start}`} href={href} title={href} target="_blank" rel="noreferrer noopener">{match[3] ? "source" : match[1]}</a>
      : <span key={`missing-${start}`} className="muted">[Source unavailable]</span>);
    offset = start + match[0].length;
  }
  parts.push(<Fragment key={`text-${offset}`}>{text.slice(offset)}</Fragment>);
  return <>{parts}</>;
}
