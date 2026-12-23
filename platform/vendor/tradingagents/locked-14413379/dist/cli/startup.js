// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * Which model a run starts on, decided once: the one given on the command line; else, resuming, the
 * session's own (with its key found now); else the configured one; else, with none named, the one usable
 * provider's default. A route is usable when it resolved (a key found), its provider runs in this version
 * and, for a ChatGPT plan, its sign-in is there. With nothing usable an interactive run opens the setup
 * (also to replace a configured model that cannot be used); a headless run, or a model the setup cannot
 * change (a flag, the environment), stops and says why.
 */
import { CONFIG_FILE, ENV } from "../config/index.js";
import { APP_NAME, HOSTED_PROVIDERS, message } from "../contracts/index.js";
import { defaultModel, defaultOf } from "../engine/index.js";
export async function resolveStartup(flags, deps, { interactive }) {
    const base = await deps.load(flags);
    const label = (route) => `${route.provider}/${route.model}`;
    // Why the settings' model cannot be used, or undefined when it can.
    const unusable = async (settings, before = base) => {
        const { model } = settings;
        if (!model)
            return (settings.problems.find((problem) => !before.problems.includes(problem)) ?? settings.problems[0] ?? "");
        if (model.provider === "chatgpt" && !(await deps.signedIn()))
            return message("session.signedOut", { app: APP_NAME });
        return undefined;
    };
    const stop = (settings, reason, notices = []) => ({
        kind: "stop",
        settings,
        notices,
        reason,
    });
    if (flags.model !== undefined) {
        const why = await unusable(base, { ...base, problems: [] });
        return why === undefined ? { kind: "ready", settings: base, notices: [] } : stop(base, why);
    }
    // A resumed session runs on its own route when it still can; else it is said, with what is used instead.
    const ran = await deps.savedRoute();
    let moved;
    if (ran) {
        const reasoning = flags.reasoning ?? ran.reasoning;
        const onIt = await deps.load({ model: label(ran), ...(reasoning ? { reasoning } : {}) });
        const why = await unusable(onIt);
        if (why === undefined)
            return { kind: "ready", settings: onIt, notices: [], route: ran };
        moved = { was: label(ran), reason: why };
    }
    const movedNotice = (settings) => moved
        ? [
            message("session.routeUnusable", {
                ...moved,
                ...(settings.model ? { now: label(settings.model) } : {}),
            }),
        ]
        : [];
    if (base.namedBy !== undefined) {
        const why = await unusable(base, { ...base, problems: [] });
        if (why === undefined)
            return { kind: "ready", settings: base, notices: movedNotice(base) };
        // The setup can replace what the config file names, not what the environment does.
        if (interactive && base.namedBy === CONFIG_FILE)
            return { kind: "setup", settings: base, notices: movedNotice(base) };
        return stop(base, why, movedNotice(base));
    }
    const signedIn = await deps.signedIn();
    const pick = defaultModel([...(signedIn ? ["chatgpt"] : []), ...base.connected]);
    if ("model" in pick) {
        const chosen = await deps.load({ ...flags, model: pick.model });
        return { kind: "ready", settings: chosen, notices: movedNotice(chosen) };
    }
    if (interactive)
        return { kind: "setup", settings: base, notices: movedNotice(base) };
    const reason = pick.choices.length > 1
        ? message("cli.chooseModel", {
            providers: pick.choices.join(", "),
            example: defaultOf(pick.choices[0]) ?? "",
        })
        : setupHelp();
    return stop(base, reason, movedNotice(base));
}
/** Every way to set a model, for a run with no terminal to set one up in. */
export function setupHelp() {
    return message("cli.setup", {
        app: APP_NAME,
        baseUrlVar: ENV.baseURL,
        modelVar: ENV.model,
        providers: HOSTED_PROVIDERS.filter((provider) => provider !== "tauric"),
    });
}
//# sourceMappingURL=startup.js.map