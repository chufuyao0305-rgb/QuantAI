import { jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * A list to choose from, as the command menu and every picker draw it: one row per choice, the selected one
 * behind the accent `›` in the selected role (the accent, bold), the characters that matched what was typed in the accent, a dim note
 * beside each label, and a dim column of group names before them where choices are grouped. A choice asked
 * about (for deletion) is drawn in red.
 */
import { Box, Text } from "ink";
import { useRef } from "react";
import { useRoles } from "./theme-context.js";
const PROMPT = "› ";
/**
 * The window of `count` choices to show in `rows` with `selected` in view: from `first` when it already
 * holds it, else moved just enough.
 */
function windowStart(count, selected, rows, first) {
    const fit = Math.max(1, rows);
    let start = Math.min(first, selected);
    if (selected >= start + fit)
        start = selected - fit + 1;
    return Math.max(0, Math.min(start, count - fit));
}
/**
 * `noteColumn`: where notes start (labels padded to it), else two cells after each label. `groupColumn`:
 * the width of the group names' column, when choices are grouped.
 */
export function ChoiceList({ choices, selected, rows, noteColumn, groupColumn, }) {
    const roles = useRoles();
    // The window stays where it was while the selection is in it, so moving within it does not scroll.
    const start = useRef(0);
    start.current = windowStart(choices.length, Math.max(0, selected), rows, start.current);
    const first = start.current;
    const shown = choices.slice(first, first + Math.max(1, rows));
    return (_jsx(Box, { flexDirection: "column", children: shown.map((choice, index) => {
            const isSelected = first + index === selected;
            const at = new Set(choice.at ?? []);
            const label = [...choice.label];
            const pad = noteColumn !== undefined ? Math.max(2, noteColumn - label.length) : 2;
            return (_jsxs(Text, { wrap: "truncate", ...(choice.danger ? roles.error : {}), children: [groupColumn ? (_jsx(Text, { ...roles.detail, children: (index === 0 || shown[index - 1]?.group !== choice.group ? (choice.group ?? "") : "").padEnd(groupColumn) })) : null, _jsx(Text, { ...(isSelected && !choice.danger ? roles.accent : {}), children: isSelected ? PROMPT : "  " }), _jsx(Text, { ...(isSelected && !choice.danger ? roles.selected : {}), children: label.map((character, position) => at.has(position) && !choice.danger ? (_jsx(Text, { ...roles.accent, bold: true, children: character }, position)) : (character)) }), choice.note ? _jsx(Text, { ...roles.detail, children: `${" ".repeat(pad)}${choice.note}` }) : null] }, choice.key));
        }) }));
}
//# sourceMappingURL=ChoiceList.js.map