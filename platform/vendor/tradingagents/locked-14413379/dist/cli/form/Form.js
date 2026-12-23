import { Fragment as _Fragment, jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * One step of a setup in place of the input and footer: its title (the title role), then a list to choose from
 * (the selected option marked in the accent; a blank row, then the selected option's detail) or a one-line
 * field, or a question the agent asked (its choices numbered, a last row typed into), then a dim row of the
 * keys. It is drawn within the rows the frame grants it; a list shows fewer options when it must.
 */
import { Box, Text, useWindowSize } from "ink";
import stringWidth from "string-width";
import { message } from "../../contracts/index.js";
import { ChoiceList } from "../ChoiceList.js";
import { matchText } from "../match.js";
import { SEPARATOR } from "../rows.js";
import { useRoles } from "../theme-context.js";
import { PICKER_ROWS, selectedOption, shownOptions } from "./picker-state.js";
import { onOwnRow } from "./question-state.js";
const PROMPT = "› ";
/** Labels wider than this (a session's question) do not push the notes' column further. */
const NOTE_COLUMN_MAX = 40;
/**
 * The rows the step takes at most: title, body, hint (a field: a blank row before its input; a list: a blank
 * row and its detail before the hint).
 */
export function formHeight(step, columns) {
    if (step.kind === "field")
        return titleRows(step.title, columns) + 3;
    if (step.kind === "question")
        return 1 + (step.header ? 1 : 0) + step.question.options.length + 1 + 1 + 1;
    const shown = Math.max(1, Math.min(PICKER_ROWS, shownOptions(step.picker).length));
    const described = step.picker.options.some((option) => option.detail);
    return 1 + (step.subtitle ? 2 : 0) + shown + 1 + (described ? 1 : 0) + 1;
}
/** How many rows a field's title takes, wrapped at words in `columns` less its indent. */
function titleRows(title, columns) {
    const width = Math.max(1, columns - 2);
    let rows = 1;
    let used = 0;
    for (const word of title.split(" ")) {
        const size = stringWidth(word);
        if (used && used + 1 + size > width) {
            rows += 1;
            used = size;
        }
        else
            used += (used ? 1 : 0) + size;
    }
    return rows;
}
export function Form({ step, rows }) {
    const roles = useRoles();
    const { columns } = useWindowSize();
    const separator = SEPARATOR;
    // Title and hints at the transcript's left edge (column 2), where the options' labels start; the title in
    // the title role, as every step's and list's heading is.
    const title = (_jsxs(Text, { ...roles.title, wrap: "truncate", children: ["  ", step.title] }));
    if (step.kind === "question")
        return _jsx(Question, { step: step, rows: rows, columns: columns });
    if (step.kind === "field") {
        const { text, cursor } = step.shown;
        return (_jsxs(Box, { flexDirection: "column", children: [rows >= 4 ? (_jsx(Box, { paddingLeft: 2, marginBottom: 1, children: _jsx(Text, { ...roles.title, children: step.title }) })) : null, _jsxs(Text, { wrap: "truncate", children: [_jsx(Text, { ...roles.accent, children: PROMPT }), text.slice(0, cursor), _jsx(Text, { inverse: true, children: text.slice(cursor, cursor + 1) || " " }), text.slice(cursor + 1)] }), rows >= 2 ? (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", step.hint ?? message("form.fieldHint", { separator })] })) : null] }));
    }
    const { picker } = step;
    const chosen = selectedOption(picker);
    // The hint first, then the detail, the blank row above it, the title; the options get the rows left.
    const hint = rows >= 2;
    // The detail row only when the list's options have details: a blank row, never two, above the keys.
    const described = picker.options.some((option) => option.detail);
    const detail = described && rows >= 3;
    const blank = rows >= (described ? 4 : 3);
    const titled = rows >= (described ? 5 : 4);
    // A subtitle under the title, and a blank row before the options.
    const subtitled = titled && step.subtitle !== undefined;
    const room = Math.max(1, rows - [hint, detail, blank, titled].filter(Boolean).length - (subtitled ? 2 : 0));
    const shown = shownOptions(picker);
    const at = chosen ? shown.indexOf(chosen) : -1;
    // Grouped options name their group before the first of each run shown, in a column wide enough for all.
    const groups = picker.options.map((option) => option.group ?? "");
    const groupColumn = groups.some(Boolean) ? Math.max(...groups.map((group) => group.length)) + 2 : 0;
    // Notes (a status such as ready or current) line up in a column after the widest label of all the
    // options, so it holds while typing filters them; a label too long for the column keeps its note close.
    const noteColumn = picker.options.some((option) => option.note)
        ? Math.min(NOTE_COLUMN_MAX, Math.max(...picker.options.map((option) => [...option.label].length))) + 2
        : undefined;
    return (_jsxs(Box, { flexDirection: "column", children: [titled ? title : null, subtitled ? (_jsxs(_Fragment, { children: [_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", step.subtitle] }), _jsx(Text, { children: " " })] })) : null, shown.length === 0 ? (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", message("form.noMatch", { query: picker.query })] })) : (_jsx(ChoiceList, { choices: shown.map((option) => ({
                    key: option.id,
                    label: option.label,
                    at: matchText(picker.query, option.label)?.at ?? [],
                    ...(option.note ? { note: option.note } : {}),
                    ...(option.group ? { group: option.group } : {}),
                    ...(picker.confirming === option.id ? { danger: true } : {}),
                })), selected: at, rows: room, ...(groupColumn ? { groupColumn } : {}), ...(noteColumn !== undefined ? { noteColumn } : {}) })), blank ? _jsx(Text, { children: " " }) : null, detail ? (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", chosen?.detail ?? ""] })) : null, hint ? (picker.confirming !== undefined && step.deleteConfirm ? (_jsxs(Text, { ...roles.error, wrap: "truncate", children: ["  ", step.deleteConfirm] })) : (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", picker.query
                        ? message("form.filtering", { query: picker.query, separator, esc: step.esc ?? "back" })
                        : message("form.pickHint", {
                            separator,
                            filter: picker.filters === true,
                            deletes: step.deleteConfirm !== undefined,
                            esc: step.esc ?? "back",
                        })] }))) : null] }));
}
/**
 * A question the agent asked: the question (title role) with where it is among several at the right, its short
 * name under it, its choices numbered with their notes in a column, the last row to type an answer of one's
 * own (a cursor there when it is selected), a blank row, and the keys.
 */
function Question({ step, rows, columns, }) {
    const roles = useRoles();
    const { question } = step;
    const own = onOwnRow(question);
    const count = question.options.length;
    // The hint first, the blank row above it, then the title and its header; the rows go to the choices.
    const hint = rows >= 2;
    const blank = rows >= 3;
    const titled = rows >= 4;
    const headed = Boolean(step.header) && rows >= 5;
    const width = Math.max(10, columns);
    const titleText = `  ${step.title}`;
    const gap = step.position ? Math.max(2, width - stringWidth(titleText) - stringWidth(step.position)) : 0;
    const labelWidth = Math.min(40, Math.max(0, ...question.options.map((option) => stringWidth(option.label))));
    const number = (index) => `${String(index + 1).padStart(String(count + 1).length)}  `;
    const typed = question.own.line.value;
    const cursor = question.own.line.cursor;
    return (_jsxs(Box, { flexDirection: "column", children: [titled ? (_jsxs(Text, { wrap: "truncate", children: [_jsx(Text, { ...roles.title, children: titleText }), step.position ? _jsx(Text, { ...roles.detail, children: `${" ".repeat(gap)}${step.position}` }) : null] })) : null, headed ? (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", step.header] })) : null, question.options.map((option, index) => {
                const selected = index === question.selected;
                return (_jsxs(Text, { wrap: "truncate", children: [_jsx(Text, { ...(selected ? roles.accent : {}), children: selected ? PROMPT : "  " }), _jsx(Text, { ...roles.detail, children: number(index) }), _jsx(Text, { ...(selected ? roles.selected : {}), children: option.label }), option.note ? (_jsx(Text, { ...roles.detail, children: `${" ".repeat(Math.max(2, labelWidth - stringWidth(option.label) + 2))}${option.note}` })) : null] }, option.id));
            }), _jsxs(Text, { wrap: "truncate", children: [_jsx(Text, { ...(own ? roles.accent : {}), children: own ? PROMPT : "  " }), _jsx(Text, { ...roles.detail, children: number(count) }), own ? (_jsxs(_Fragment, { children: [typed.slice(0, cursor), _jsx(Text, { inverse: true, children: typed.slice(cursor, cursor + 1) || " " }), typed.slice(cursor + 1), typed ? null : _jsx(Text, { ...roles.detail, children: step.own })] })) : typed ? (_jsx(Text, { children: typed })) : (_jsx(Text, { ...roles.detail, children: step.own }))] }), blank ? _jsx(Text, { children: " " }) : null, hint ? (_jsxs(Text, { ...roles.detail, wrap: "truncate", children: ["  ", message("form.questionHint", { count, separator: SEPARATOR, esc: step.esc ?? "back" })] })) : null] }));
}
//# sourceMappingURL=Form.js.map