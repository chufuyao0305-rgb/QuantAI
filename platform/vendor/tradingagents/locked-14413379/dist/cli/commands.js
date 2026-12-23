// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * The slash commands: one registry that the command menu, `/help` and the input all read. A command acts
 * through the app's actions only, so it never reaches into the views.
 */
import { homedir } from "node:os";
import { dirname, resolve } from "node:path";
import { writeAtomic } from "../config/index.js";
import { errorText, message } from "../contracts/index.js";
import { CHANGELOG } from "./changelog.generated.js";
import { BACK } from "./form/form-ui.js";
import { REPO, SITE } from "./links.js";
import { ranked } from "./match.js";
import { homePath } from "./output.js";
import { reportPdf, uncovered } from "./report/pdf.js";
import { SEPARATOR } from "./rows.js";
/** The keys, for `/help`. */
const KEYS = [
    ["Enter", "send; on an empty input, send the next question queued"],
    ["Shift+Enter", "a new line; also Alt+Enter, Ctrl+J, or \\ then Enter"],
    ["Up, Down", "earlier questions"],
    ["Ctrl+R", "search earlier questions"],
    ["Shift+Tab", "switch mode: auto (the agent decides how to work) or plan (it proposes a plan first)"],
    ["Esc", "stop the answer, or close a menu"],
    ["Ctrl+C", "clear the input, stop the answer, or leave"],
    ["Ctrl+D", "leave (with an empty input)"],
];
export const COMMANDS = [
    {
        name: "help",
        summary: "commands and keys",
        whileRunning: true,
        run(context) {
            context.list({
                sections: [
                    {
                        heading: message("app.helpCommands"),
                        rows: COMMANDS.map((command) => ({ name: `/${command.name}`, text: command.summary })),
                    },
                    { heading: message("app.helpKeys"), rows: KEYS.map(([name, text]) => ({ name, text })) },
                ],
            }, [REPO, SITE]);
        },
    },
    {
        name: "status",
        summary: "model, data, sync and session",
        whileRunning: true,
        run(context) {
            const { info } = context;
            const rows = [
                ["model", `${info.model} (${info.provider})`],
                ["context", info.contextWindow ? message("app.tokens", { count: info.contextWindow }) : undefined],
                ["data", info.data],
                ["sync", info.sync],
                ["session", info.session],
                ["version", info.version],
            ];
            context.list({
                sections: [
                    {
                        labels: true,
                        rows: rows.flatMap(([name, text]) => (text === undefined ? [] : [{ name, text }])),
                    },
                ],
            });
        },
    },
    {
        name: "new",
        summary: "start a new session",
        whileRunning: false,
        run(context) {
            context.newSession();
        },
    },
    {
        name: "resume",
        summary: "resume an earlier session, here or in your Tauric account",
        whileRunning: false,
        run(context) {
            context.resume();
        },
    },
    {
        name: "model",
        summary: "choose the model this session and new ones run on",
        whileRunning: false,
        run(context) {
            context.setup("model");
        },
    },
    {
        name: "login",
        summary: "connect a provider, or add a Tauric API key",
        whileRunning: false,
        run(context) {
            context.setup("login");
        },
    },
    {
        name: "agents",
        summary: "the agents the main agent can ask",
        whileRunning: true,
        run(context, args) {
            showCatalog(context, context.info.agents ?? [], args, "agent");
        },
    },
    {
        name: "skills",
        summary: "the skills the main agent can load",
        whileRunning: true,
        run(context, args) {
            showCatalog(context, context.info.skills ?? [], args, "skill");
        },
    },
    {
        name: "export",
        summary: "save the last answer as a PDF report, the transcript as Markdown, or both",
        whileRunning: true,
        run(context, args) {
            // `pdf` or `md`, then the file as typed (its own spaces kept); a bare path is the transcript's.
            const direct = /^(pdf|md)(?:\s+([\s\S]*))?$/i.exec(args);
            const kind = (direct?.[1]?.toLowerCase() ?? "md");
            const typed = direct ? (direct[2] ?? "") : args;
            if (!args)
                return context.flow((ui) => exportFlow(context, ui));
            if (kind === "pdf" && !context.report())
                return context.notice("warn", message("app.noReport"));
            void exportTo(context, [{ kind, path: typed ? expandHome(typed) : defaultPath(context, kind) }]);
        },
    },
    {
        name: "copy",
        summary: "copy the last answer to the clipboard",
        whileRunning: true,
        run(context) {
            const answer = context.answer();
            if (!answer)
                return context.notice("warn", message("app.noAnswerToCopy"));
            const copied = context.copy(answer);
            if (copied.local)
                return context.say([message("app.copied")]);
            if (!copied.terminal)
                return context.notice("warn", message("app.copyTooLong"));
            if (copied.unsupported)
                return context.notice("warn", message("app.copyUnsupported"));
            context.say([message("app.copiedThroughTerminal")]);
        },
    },
    {
        name: "changelog",
        summary: "what changed in this version",
        whileRunning: true,
        run(context) {
            const { version } = context.info;
            const notes = CHANGELOG.find((entry) => entry.version === version);
            if (!notes?.sections.length)
                return context.say([message("app.noNotes", { version })]);
            // The version's own items under the version, then each group under its heading.
            context.list({
                sections: notes.sections.map((section) => ({
                    heading: section.heading ?? version,
                    items: section.items,
                })),
            });
        },
    },
    {
        name: "exit",
        summary: "leave",
        whileRunning: true,
        run(context) {
            context.exit();
        },
    },
];
/** Where an export goes when no path is given: the working directory, named after the session. */
function defaultPath(context, kind) {
    return resolve(`tradingagents-${context.info.session ?? "session"}.${kind}`);
}
/** A path as typed, `~` taken as the home folder. */
function expandHome(path) {
    return resolve(path === "~" ? homedir() : path.replace(/^~(?=[/\\])/, homedir()));
}
/**
 * Write each of `files`, the report (`pdf`) or the transcript (`md`), then say where in one block; a file that
 * could not be written is an error notice of its own.
 */
async function exportTo(context, files) {
    const saved = [];
    for (const { kind, path } of files) {
        const what = kind === "pdf" ? "report" : "transcript";
        const report = kind === "pdf" ? context.report() : undefined;
        if (kind === "pdf" && !report) {
            context.notice("warn", message("app.noReport"));
            continue;
        }
        // Owner-only: a transcript or report holds the questions and what the tools returned.
        const error = await (report ? reportPdf(report) : Promise.resolve(context.transcript()))
            .then((data) => writeAtomic(path, data, { mode: 0o600 }))
            .then(() => undefined, (failure) => failure ?? new Error("export failed"));
        if (error !== undefined) {
            context.notice("error", message("app.exportFailed", { path: homePath(path), what, reason: errorText(error) }));
            continue;
        }
        const missing = report ? uncovered(report) : 0;
        saved.push(message("app.exported", { path: homePath(path), what }), ...(missing ? [message("app.uncovered", { count: missing })] : []));
    }
    if (saved.length)
        context.say(saved);
}
/**
 * Bare `/export`: what to save (the report, the transcript, or both), then where, the working directory's
 * file offered; Esc on the path goes back to the choice. Choosing the report with no answer yet says so and
 * asks again.
 */
async function exportFlow(context, ui) {
    let start;
    for (;;) {
        const answered = context.report() !== undefined;
        const what = await ui.pick({
            title: message("app.exportWhat"),
            esc: "close",
            options: [
                {
                    id: "pdf",
                    label: message("app.exportPdf"),
                    note: message(answered ? "app.exportPdfNote" : "app.exportNoAnswer"),
                },
                { id: "md", label: message("app.exportMd"), note: message("app.exportMdNote") },
                {
                    id: "both",
                    label: message("app.exportBoth"),
                    note: message(answered ? "app.exportBothNote" : "app.exportNoAnswer"),
                },
            ],
            start: start ?? (answered ? "pdf" : "md"),
        });
        if (what === BACK)
            return;
        start = what;
        if (what !== "md" && !answered) {
            context.notice("warn", message("app.noReport"));
            continue;
        }
        // Both: one name, the two extensions added to it.
        const offered = defaultPath(context, what === "both" ? "md" : what);
        const field = await ui.field({
            title: message(what === "both" ? "app.exportWhereBoth" : "app.exportWhere"),
            kind: "text",
            initial: homePath(what === "both" ? offered.replace(/\.md$/, "") : offered),
            hint: message("app.exportWhereHint", { separator: SEPARATOR }),
        });
        if (field === BACK)
            continue;
        const typed = field.take() || homePath(offered);
        const path = expandHome(typed);
        if (what === "both") {
            const base = path.replace(/\.(pdf|md)$/i, "");
            await exportTo(context, [
                { kind: "pdf", path: `${base}.pdf` },
                { kind: "md", path: `${base}.md` },
            ]);
        }
        else
            await exportTo(context, [{ kind: what, path }]);
        return;
    }
}
/**
 * `/agents` or `/skills`: built-in items, then the user's grouped by the folder they come from, one row each
 * (its description cut to one row; an item this session cannot offer says so). With a name: that item in full.
 */
function showCatalog(context, items, name, kind) {
    const row = (item) => ({
        name: item.name,
        text: oneParagraph(item.description),
        ...(item.available ? {} : { warn: message("app.catalogUnavailable") }),
    });
    if (name) {
        const item = items.find((candidate) => candidate.name.toLowerCase() === name.toLowerCase());
        if (!item) {
            context.notice("warn", message("app.catalogNone", { kind, name }));
            return;
        }
        context.list({
            sections: [
                {
                    heading: item.name,
                    aside: item.builtIn ? message("app.catalogBuiltInAside") : homePath(item.source),
                    rows: [],
                    note: [
                        item.description.trim(),
                        ...(item.available ? [] : [message("app.catalogUnavailable")]),
                    ].join("\n\n"),
                },
            ],
        });
        return;
    }
    const builtIn = items.filter((item) => item.builtIn);
    const folders = new Map();
    for (const item of items.filter((candidate) => !candidate.builtIn)) {
        const folder = homePath(dirname(item.source));
        folders.set(folder, [...(folders.get(folder) ?? []), item]);
    }
    const sections = [
        ...(builtIn.length ? [{ heading: message("app.catalogBuiltIn"), rows: builtIn.map(row) }] : []),
        ...[...folders].map(([folder, mine]) => ({
            heading: message("app.catalogUser"),
            aside: folder,
            rows: mine.map(row),
        })),
    ];
    // How to read one in full, under the last section.
    const last = sections.at(-1);
    if (last)
        last.note = message("app.catalogOne", { kind });
    context.list({ oneLine: true, sections });
}
/** Text as one paragraph: its line breaks as spaces. */
function oneParagraph(text) {
    return text.replace(/\s+/g, " ").trim();
}
/** The commands matching what follows the slash, best first (see match.ts), else in registry order. */
export function matching(typed) {
    return ranked(COMMANDS, typed.replace(/^\//, ""), (command) => command.name).map(({ item }) => item);
}
/** `/name args` read from the input, or undefined when the input is not a command. */
export function parseCommand(input) {
    const match = /^\/(\S*)\s*([\s\S]*)$/.exec(input.trim());
    return match ? { name: (match[1] ?? "").toLowerCase(), args: (match[2] ?? "").trim() } : undefined;
}
//# sourceMappingURL=commands.js.map