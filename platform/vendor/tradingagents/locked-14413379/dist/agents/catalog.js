import { readdir, readFile, stat } from "node:fs/promises";
import { basename, dirname, join } from "node:path";
import { errorText, message } from "../contracts/index.js";
import { parseAgentFile } from "./agent-file.js";
import { BUILTIN_AGENTS, BUILTIN_SKILLS } from "./builtin.generated.js";
import { listSkillFiles } from "./skill-dir.js";
import { parseSkill } from "./skill-file.js";
/** Where a built-in agent or skill comes from, as `/agents` and `/skills` show it. */
export const BUILT_IN = "built-in";
export function builtinCatalog() {
    return {
        agents: BUILTIN_AGENTS.map((agent) => ({ ...agent, source: BUILT_IN })),
        skills: BUILTIN_SKILLS.map((skill) => ({ ...skill, source: BUILT_IN })),
        notices: [],
    };
}
/**
 * The built-in agents and skills with the user's: the agent files in `agents` and the skills in
 * `skills`, over the skills in `shared` (`~/.agents/skills`). `tools`: every tool an agent may name; a
 * user agent naming another, a pattern matching none, or a skill there is not, is skipped.
 */
export async function loadCatalog(dirs, tools) {
    const notices = [];
    const skip = (path, problem) => notices.push(message("agentFiles.skipped", { path, problem }));
    const skillsIn = (root) => userFiles(root, "dirs", skip, (path, text) => {
        const dir = dirname(path);
        const { skill, warnings } = parseSkill(path, text, {
            dir: basename(dir),
            files: listSkillFiles(dir),
            strict: false,
        });
        for (const warning of warnings)
            notices.push(message("agentFiles.warning", { path, problem: warning }));
        return skill;
    });
    const skills = layered([
        builtinCatalog().skills,
        ...(dirs.shared ? [await skillsIn(dirs.shared)] : []),
        await skillsIn(dirs.skills),
    ], skip, notices);
    const known = new Set(skills.map((skill) => skill.name));
    const agents = (await userFiles(dirs.agents, "files", skip, (path, text) => parseAgentFile(path, text))).filter((agent) => {
        const problem = matchTools(agent.tools, tools).missing.map((tool) => `no tool matches ${tool}`)[0] ??
            agent.skills.filter((skill) => !known.has(skill)).map((skill) => `there is no skill ${skill}`)[0];
        if (problem)
            skip(agent.source, problem);
        else if (agent.model !== undefined)
            notices.push(message("agentFiles.modelReserved", { path: agent.source }));
        return !problem;
    });
    // A user's agent replaces a built-in one of its name, as /agents shows; skills say so, as their standard asks.
    return { agents: layered([builtinCatalog().agents, agents], skip), skills, notices };
}
/**
 * The tools `patterns` name among `names`, in the order of `names`, and the patterns that match none.
 * A pattern is a name, or one with `*` standing for any run of characters.
 */
export function matchTools(patterns, names) {
    const tests = patterns.map((pattern) => ({
        pattern,
        test: new RegExp(`^${pattern.split("*").map(escapePattern).join(".*")}$`),
    }));
    return {
        tools: names.filter((name) => tests.some(({ test }) => test.test(name))),
        missing: tests.filter(({ test }) => !names.some((name) => test.test(name))).map(({ pattern }) => pattern),
    };
}
/** An agent's prompt with the recipes of the skills it lists. */
export function withSkills(agent, skills) {
    const recipes = agent.skills.flatMap((name) => {
        const skill = skills.find((item) => item.name === name);
        return skill ? [`Skill ${skill.name}:\n${skill.body}`] : [];
    });
    return [agent.prompt, ...recipes].join("\n\n");
}
/**
 * The items of `layers`, lowest precedence first, one per name: an item replaces one of its name from a
 * lower layer (said in `notices`, when given); a second item of one name in a layer is skipped.
 */
function layered(layers, skip, notices) {
    const byName = new Map();
    for (const layer of layers) {
        const taken = new Map();
        for (const item of layer) {
            const first = taken.get(item.name);
            if (first !== undefined) {
                skip(item.source, `${first} is named ${item.name} too`);
                continue;
            }
            taken.set(item.name, item.source);
            const shadowed = byName.get(item.name);
            if (shadowed && notices)
                notices.push(message("agentFiles.shadows", { path: item.source, name: item.name, other: shadowed.source }));
            byName.set(item.name, item);
        }
    }
    return [...byName.values()];
}
/** The user's files of one kind under `root`, parsed, in path order; a missing directory has none. */
async function userFiles(root, layout, skip, parse) {
    let entries;
    try {
        entries = await readdir(root, { withFileTypes: true });
    }
    catch (error) {
        if (error.code !== "ENOENT")
            skip(root, errorText(error));
        return [];
    }
    // A skill's directory may be a link to one, as clients that share skills install them.
    const isDir = async (entry) => entry.isDirectory() ||
        (entry.isSymbolicLink() &&
            (await stat(join(root, entry.name)).catch(() => undefined))?.isDirectory() === true);
    const kept = await Promise.all(entries.map(async (entry) => (layout === "files" ? entry.isFile() && entry.name.endsWith(".md") : await isDir(entry))
        ? entry
        : undefined));
    const paths = kept
        .filter((entry) => entry !== undefined)
        .map((entry) => (layout === "files" ? join(root, entry.name) : join(root, entry.name, "SKILL.md")))
        .sort();
    const found = [];
    for (const path of paths) {
        let text;
        try {
            text = await readFile(path, "utf8");
        }
        catch (error) {
            // A directory without SKILL.md is not a skill (another client's store, say); one there but unread is said.
            if (error.code !== "ENOENT")
                skip(path, errorText(error));
            continue;
        }
        try {
            found.push({ ...parse(path, text), source: path });
        }
        catch (error) {
            // The parser's message starts with the file (and line), which the notice names already.
            const problem = errorText(error);
            const at = problem.startsWith(path) ? /^:(\d+)?:? ?/.exec(problem.slice(path.length)) : null;
            skip(path, at ? `${at[1] ? `line ${at[1]}: ` : ""}${problem.slice(path.length + at[0].length)}` : problem);
        }
    }
    return found;
}
function escapePattern(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
//# sourceMappingURL=catalog.js.map