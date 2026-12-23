import { printable } from "../../contracts/index.js";
import { decodeEntities } from "../entities.js";
import { lexAnswer } from "../lex.js";
/** A citation as the answer shows it, numbered: [1], [2, 3]. */
const CITATION = /\[\d+(?:,\s*\d+)*\]/g;
/** `source`, an answer in Markdown, as report parts. */
export function reportParts(source) {
    return parts(lexAnswer(source));
}
function parts(tokens) {
    return tokens.flatMap((token) => {
        switch (token.type) {
            case "heading": {
                const { depth, tokens: inner } = token;
                return [{ kind: "heading", depth, runs: runs(inner) }];
            }
            case "paragraph":
                return [{ kind: "paragraph", runs: runs(token.tokens) }];
            case "text": {
                const text = token;
                return [
                    { kind: "paragraph", runs: text.tokens ? runs(text.tokens) : plain(decodeEntities(text.text)) },
                ];
            }
            case "list": {
                const list = token;
                return [
                    {
                        kind: "list",
                        ordered: list.ordered,
                        start: typeof list.start === "number" ? list.start : 1,
                        items: list.items.map((item) => parts(item.tokens)),
                    },
                ];
            }
            case "table": {
                const table = token;
                return [
                    {
                        kind: "table",
                        header: table.header.map((cell) => cellText(cell.tokens)),
                        rows: table.rows.map((row) => row.map((cell) => cellText(cell.tokens))),
                        align: table.align.map((align) => align ?? "left"),
                    },
                ];
            }
            case "code":
                return [{ kind: "code", text: printable(token.text) }];
            case "blockquote":
                return [{ kind: "quote", parts: parts(token.tokens) }];
            case "hr":
                return [{ kind: "rule" }];
            case "space":
            case "def":
                return [];
            default:
                return "raw" in token && String(token.raw).trim()
                    ? [{ kind: "paragraph", runs: plain(String(token.raw).trim()) }]
                    : [];
        }
    });
}
/** Text in the body style, its citations marked. */
function plain(text, style = {}) {
    const out = [];
    let at = 0;
    for (const match of printable(text).matchAll(CITATION)) {
        const index = match.index ?? 0;
        if (index > at)
            out.push({ ...style, text: printable(text).slice(at, index) });
        out.push({ ...style, text: match[0], cite: true });
        at = index + match[0].length;
    }
    const rest = printable(text).slice(at);
    if (rest)
        out.push({ ...style, text: rest });
    return out;
}
function runs(tokens, style = {}) {
    return merged((tokens ?? []).flatMap((token) => {
        switch (token.type) {
            case "strong":
                return runs(token.tokens, { ...style, bold: true });
            case "em":
                return runs(token.tokens, { ...style, italic: true });
            case "del":
                return runs(token.tokens, style);
            case "codespan":
                return [{ ...style, text: printable(decodeEntities(token.text)), code: true }];
            case "link": {
                const link = token;
                // Only web links are kept as links; anything else is its text.
                const href = /^https?:\/\//i.test(link.href) ? { link: printable(link.href) } : {};
                return runs(link.tokens, { ...style, ...href });
            }
            case "image": {
                const image = token;
                return plain(image.text, style);
            }
            case "br":
                return [{ ...style, text: "\n" }];
            case "html": {
                const raw = String(token.raw);
                return /^<br\s*\/?>$/i.test(raw.trim()) ? [{ ...style, text: "\n" }] : plain(raw, style);
            }
            case "text": {
                const text = token;
                return text.tokens ? runs(text.tokens, style) : plain(decodeEntities(text.text), style);
            }
            case "escape":
                return plain(token.text, style);
            default:
                return "raw" in token ? plain(String(token.raw), style) : [];
        }
    }));
}
/** Neighbouring runs of one style as one. */
function merged(list) {
    const out = [];
    for (const run of list) {
        const last = out.at(-1);
        const { text: _a, ...a } = last ?? { text: "" };
        const { text: _b, ...b } = run;
        if (last && !run.cite && !last.cite && JSON.stringify(a) === JSON.stringify(b))
            last.text += run.text;
        else
            out.push({ ...run });
    }
    return out;
}
/** A table cell as plain text: a table cell holds one line. */
function cellText(tokens) {
    return runs(tokens)
        .map((run) => run.text)
        .join("")
        .replace(/\s+/g, " ")
        .trim();
}
//# sourceMappingURL=layout.js.map