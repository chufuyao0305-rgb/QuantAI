// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/** The model a run uses when none is chosen. */
import { PROVIDER_IDS } from "../contracts/index.js";
import { CATALOG, CATALOG_PROVIDERS, modelInfo, offeredLevels, } from "./catalog.js";
/** The provider a first setup recommends: Tauric, whose one key serves both data and a model. */
export const RECOMMENDED = "tauric";
/** A provider's default model as "provider/id", when the catalog lists one. */
export function defaultOf(provider) {
    const listed = CATALOG[provider];
    const id = listed?.find((model) => model.role === "default")?.id;
    return id === undefined ? undefined : `${provider}/${id}`;
}
/**
 * With no model chosen: the default of the one provider that can be used (Tauric only when no other
 * can), else the providers to choose from (none, or several).
 */
export function defaultModel(usable) {
    const choices = PROVIDER_IDS.filter((provider) => usable.includes(provider) && defaultOf(provider) !== undefined);
    // A Tauric key also serves data: beside one other provider, that one's model is used.
    const others = choices.filter((provider) => provider !== "tauric");
    const pool = others.length ? others : choices;
    const only = pool.length === 1 ? defaultOf(pool[0]) : undefined;
    return only ? { model: only } : { choices: pool };
}
/** The models the catalog lists for `provider`, each with its role; OpenRouter's grouped by family. */
export function modelsOf(provider) {
    if (!CATALOG_PROVIDERS.includes(provider))
        return [];
    const options = CATALOG[provider].map(({ id, role }) => {
        const info = modelInfo(provider, id);
        const family = provider === "openrouter" ? id.slice(0, id.indexOf("/")) : undefined;
        return {
            id,
            name: info?.name ?? id,
            role,
            ...(family ? { family } : {}),
            ...(info?.context ? { context: info.context } : {}),
            ...(info?.cost ? { cost: info.cost } : {}),
            reasoning: offeredLevels(provider, id),
        };
    });
    // A family's models together, the families in the order the list first names them (the default's first).
    const families = [...new Set(options.map((option) => option.family))];
    return options
        .map((option, at) => ({ option, at }))
        .sort((a, b) => families.indexOf(a.option.family) - families.indexOf(b.option.family) || a.at - b.at)
        .map(({ option }) => option);
}
//# sourceMappingURL=model-default.js.map