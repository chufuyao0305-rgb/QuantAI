import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * The input: the `›` and the text being typed, between two rules, in the accent while it waits and grey
 * while a question runs. It stays mounted while a question runs, so nothing below the answer moves. In a
 * window too small for the rules it is a bare `›` line.
 */
import { Box, Text } from "ink";
import { message } from "../contracts/index.js";
import { editorRows } from "./line-editor.js";
import { useRoles, useTheme } from "./theme-context.js";
const PROMPT = "› ";
/** Smaller than this and the rules would crowd the answer out: a bare prompt instead. */
const BOX_MIN = { columns: 24, rows: 10 };
/** The rows the input takes at this size: the rules count. */
export function composerHeight(line, columns, rows) {
    const boxed = columns >= BOX_MIN.columns && rows >= BOX_MIN.rows;
    return contentRows(line, columns, rows).length + (boxed ? 2 : 0);
}
/** The most rows the typed text may take: eight, or less in a short window. */
function maxRows(rows) {
    return Math.max(1, Math.min(8, Math.floor(rows * 0.3)));
}
function contentRows(line, columns, rows) {
    const width = Math.max(1, columns);
    if (line.value === "") {
        const placeholder = message("app.placeholder");
        return [
            { before: PROMPT, cursor: placeholder.slice(0, 1), after: placeholder.slice(1), placeholder: true },
        ];
    }
    return editorRows(PROMPT, line, width, maxRows(rows)).map((row) => ({ ...row, placeholder: false }));
}
/** `busy`: a question is running. */
export function Composer({ line, columns, rows, busy = false, }) {
    const { unicode } = useTheme();
    const roles = useRoles();
    const boxed = columns >= BOX_MIN.columns && rows >= BOX_MIN.rows;
    const shown = contentRows(line, columns, rows);
    // The chrome: in the accent while it waits for a question; secondary while one runs or without colour.
    const chrome = !busy && roles.accent.color ? roles.accent : roles.detail;
    const body = (_jsx(Box, { flexDirection: "column", children: shown.map((row, index) => {
            // The prompt is drawn in the chrome's colour; it is only ever at the start of the first row.
            const prompt = index === 0 && row.before.startsWith(PROMPT);
            const before = prompt ? row.before.slice(PROMPT.length) : row.before;
            return (_jsxs(Text, { wrap: "truncate", children: [prompt ? _jsx(Text, { ...chrome, children: PROMPT }) : null, before, row.cursor !== undefined ? _jsx(Text, { inverse: true, children: row.cursor }) : null, _jsx(Text, { ...(row.placeholder ? roles.detail : {}), children: row.after })] }, index));
        }) }));
    if (!boxed)
        return body;
    // Cut, never wrapped: a resize can draw this frame once more at the new width before it is redone.
    const rule = (_jsx(Text, { ...chrome, wrap: "truncate", children: (unicode ? "─" : "-").repeat(columns) }));
    return (_jsxs(Box, { flexDirection: "column", children: [rule, body, rule] }));
}
//# sourceMappingURL=Composer.js.map