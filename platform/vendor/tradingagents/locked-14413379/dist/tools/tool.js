// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * What a tool is to the agent loop: a name and description the model reads, an input schema the
 * model's arguments are checked against, and a function the engine runs in a context it sets.
 */
import { z } from "zod";
import { ID, NAME_CHARS, referenceTo } from "./references.js";
/** Declare a tool, keeping its types for `run`. */
export function defineTool(tool) {
    return tool;
}
const REFERENCE = z
    .object({
    ref: z.string().regex(ID).describe("The result's id"),
    path: z
        .string()
        .optional()
        .describe("A part of its data, such as closes or closes[-1]; all of it when left out"),
})
    .strict()
    .describe(`a reference to an earlier result's data, such as ${referenceTo("e7", "closes")} or ${referenceTo("e7", "closes[-1]")}`);
/** A value the model may give directly or as a reference to an earlier result. */
export function refable(schema) {
    return z.union([schema, REFERENCE]);
}
/** The properties the model is shown for each `wholeResult`. */
const WHOLE = new WeakMap();
/**
 * An earlier result taken whole, `what` saying which (such as "A price_history result"), and with `named`
 * a label that names it in the tool's output. References are put in place before arguments are checked,
 * so the check reads the result's record; the model is shown the form it writes, {"ref": "e7"} with no
 * path (see `inputSchema`).
 */
export function wholeResult(what, { named = false } = {}) {
    const schema = z
        .record(z.string(), z.unknown())
        .describe(named
        ? `${what}, referenced whole: ${referenceTo("e7")}, or with a name for it, {"ref":"e7","label":"NVDA"}`
        : `${what}, referenced whole: ${referenceTo("e7")}`);
    WHOLE.set(schema, {
        ref: { type: "string", pattern: ID.source, description: "The result's id" },
        ...(named
            ? {
                label: {
                    type: "string",
                    minLength: 1,
                    maxLength: NAME_CHARS,
                    description: "A name for it, such as its symbol",
                },
            }
            : {}),
    });
    return schema;
}
/** The JSON Schema of a tool's arguments, as the model reads it. */
export function inputSchema(tool) {
    return z.toJSONSchema(tool.input, {
        io: "input",
        override: ({ zodSchema, jsonSchema }) => {
            const properties = WHOLE.get(zodSchema);
            if (!properties)
                return;
            const { description } = jsonSchema;
            for (const key of Object.keys(jsonSchema))
                delete jsonSchema[key];
            Object.assign(jsonSchema, {
                type: "object",
                properties,
                required: ["ref"],
                additionalProperties: false,
                description,
            });
        },
    });
}
/**
 * A tool's refusal to answer as asked (a price series asked of a tool that reads values, say). The call
 * counts as failed, and the message tells the model what it can do instead.
 */
export class ToolRefusalError extends Error {
    name = "ToolRefusalError";
}
//# sourceMappingURL=tool.js.map