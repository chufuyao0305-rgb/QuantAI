import { Fragment as _Fragment, jsx as _jsx, jsxs as _jsxs } from "react/jsx-runtime";
// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * The welcome block, the scrollback's first: the mark beside two lines (the name and version, the model
 * and data); then an announcement, if any (news, or where to get a key), a line of examples and a line of keys. Left-aligned at the gutter, and
 * written once like any finished block. A narrow window keeps the text and drops the mark.
 */
import { Box, Text } from "ink";
import stringWidth from "string-width";
import { APP_TITLE, message, printable } from "../contracts/index.js";
import { hyperlink, SIGN_UP, SITE } from "./links.js";
import { SEPARATOR } from "./rows.js";
import { useRoles, useTheme } from "./theme-context.js";
/** Where to get a Tauric API key, its address a hyperlink. */
function keyAsk(unicode) {
    const [before = "", after = ""] = message("app.getKey").split(SIGN_UP.text);
    return `${before}${hyperlink(SIGN_UP.text, SIGN_UP.url, unicode)}${after}`;
}
/** Below this many columns the mark is left out. */
const WELCOME_MARK_COLUMNS = 60;
/** The mark, a prompt (`>_`), in the accent; the two lines sit beside its second and fourth rows. */
const MARK = ["▄▖", " ▀▙▖", "  ▄▛▘", "▄▛▘  ▗▄▄▄▖"];
const MARK_WIDTH = Math.max(...MARK.map((row) => row.length));
/** The two lines' rows beside the mark. */
const PLACES = [1, 3];
/**
 * An announcement under the header, every kind the same way: a block of its own, a blank row above it (the
 * examples below keep one above them), the glyph in the brand's touch, its lines in the detail role, wrapped
 * under the text so nothing is cut.
 */
function Announcement({ lines }) {
    const { unicode } = useTheme();
    const roles = useRoles();
    const brand = roles.accent.color ? roles.accent : roles.detail;
    return (_jsxs(Box, { marginTop: 1, children: [_jsx(Box, { width: 2, flexShrink: 0, children: _jsx(Text, { ...brand, children: unicode ? "✦" : "*" }) }), _jsx(Box, { flexDirection: "column", children: lines.map((line) => (_jsx(Text, { ...roles.detail, children: line }, line))) })] }));
}
export function Welcome({ version, model, keyed, news, columns, }) {
    const { unicode } = useTheme();
    const roles = useRoles();
    // The brand's touches: in the accent, or secondary without colour.
    const brand = roles.accent.color ? roles.accent : roles.detail;
    const showMark = unicode && columns >= WELCOME_MARK_COLUMNS;
    // The model and data, then the site when the whole of it fits; else the site is left out, not cut.
    const modelLine = `${printable(model)}${SEPARATOR}${message(keyed ? "app.dataTauric" : "app.dataYahoo")}`;
    const room = columns - (showMark ? MARK_WIDTH + 3 : 0);
    const site = keyed && stringWidth(`${modelLine}${SEPARATOR}${SITE.text}`) <= room;
    const lines = [
        _jsxs(Text, { wrap: "truncate", children: [_jsx(Text, { ...roles.title, children: APP_TITLE }), _jsxs(Text, { ...roles.detail, children: ["  ", printable(version)] })] }, "name"),
        _jsxs(Text, { ...roles.detail, wrap: "truncate", children: [modelLine, site ? (_jsxs(_Fragment, { children: [SEPARATOR, hyperlink(SITE.text, SITE.url, unicode)] })) : null] }, "model"),
    ];
    // With a key, the news (what is new, or a newer release); without one, where to get a key.
    const announcement = keyed
        ? news
            ? [printable(news)]
            : undefined
        : [keyAsk(unicode), message("app.addKey")];
    // Beside the mark, each line on its row and the other rows blank, so the block is as tall as the mark.
    const beside = MARK.map((_, row) => lines[PLACES.indexOf(row)] ?? (_jsx(Text, { children: " " }, `blank${row}`)));
    return (_jsxs(Box, { flexDirection: "column", marginBottom: 1, children: [showMark ? (_jsxs(Box, { children: [_jsx(Box, { flexDirection: "column", flexShrink: 0, width: MARK_WIDTH, marginRight: 3, children: MARK.map((row) => (_jsx(Text, { bold: true, ...roles.accent, children: row }, row))) }), _jsx(Box, { flexDirection: "column", children: beside })] })) : (lines), announcement ? _jsx(Announcement, { lines: announcement }) : null, _jsxs(Box, { flexDirection: "column", marginTop: 1, children: [_jsxs(Text, { ...roles.detail, wrap: "truncate", children: [message("app.tryLead"), _jsx(Text, { ...brand, children: message("app.tryExamples") })] }), _jsx(Box, { marginTop: 1, children: _jsx(Text, { ...roles.detail, wrap: "truncate", children: message("app.keyHints", { separator: SEPARATOR }) }) })] })] }));
}
//# sourceMappingURL=Welcome.js.map