import { describe, it, expect } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { SourceText } from "../../features/source-text";
const id="s_1234567890abcdef";
describe("report source references", () => {
  it("renders a saved source ID as a usable link without exposing its internal ID", () => {
    const html=renderToStaticMarkup(createElement(SourceText,{text:`Policy event [${id}]`,sources:[{source_id:id,source_url:"https://issuer.example/event"}]}));
    expect(html).toContain('href="https://issuer.example/event"');
    expect(html).not.toContain(id);
  });
  it("flags absent or unsafe sources without creating executable links", () => {
    for (const url of [undefined,"javascript:alert(1)","https://name:password@issuer.example/event"]) {
      const html=renderToStaticMarkup(createElement(SourceText,{text:`Event [${id}]`,sources:url?[{source_id:id,source_url:url}]:[]}));
      expect(html).toContain("Source unavailable"); expect(html).not.toContain("href=");
    }
  });
  it("escapes untrusted content and preserves ordinary source labels", () => {
    const html=renderToStaticMarkup(createElement(SourceText,{text:'<script>alert(1)</script> [Issuer](https://issuer.example/event)'}));
    expect(html).toContain("&lt;script&gt;"); expect(html).not.toContain("<script>");
    expect(html).toContain('>Issuer</a>');
  });
});
