/** The parsed text, or a value no reader takes for settings when it is not JSON. */
export function parseJson(text) {
    try {
        return JSON.parse(text);
    }
    catch {
        return Symbol("not JSON");
    }
}
export function isRecord(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}
/** The fields of `source` that pass their schema; each one that fails is named in `problems`. */
export function pick(source, fields, problem, problems) {
    const out = {};
    for (const [name, schema] of Object.entries(fields)) {
        if (source[name] === undefined)
            continue;
        const parsed = schema.safeParse(source[name]);
        if (parsed.success)
            out[name] = parsed.data;
        else
            problems.push(problem(name));
    }
    return out;
}
//# sourceMappingURL=json.js.map