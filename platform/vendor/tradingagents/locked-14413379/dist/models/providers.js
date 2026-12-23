import { REQUEST_MS } from "../contracts/limits.js";
import { modelInfo } from "./catalog.js";
import { chatgptClient, chatgptReplayKey } from "./chatgpt.js";
import { ChatGPTAuth } from "./chatgpt-auth.js";
import { hostedClient, hostedReplayKey } from "./hosted.js";
import { compatibleReplayKey, openAICompatibleClient, serverContextWindow } from "./openai-compatible.js";
import { scrubbingSecrets } from "./scrub.js";
/** A catalog model's input and output limits. */
function catalogLimits(provider, model) {
    const info = modelInfo(provider, model);
    return { ...(info?.input ? { input: info.input } : {}), ...(info?.output ? { output: info.output } : {}) };
}
const chatgpt = {
    client: (route, deps) => chatgptClient({
        model: route.model,
        auth: signIn(deps),
        ...(route.reasoning ? { reasoning: route.reasoning } : {}),
        ...(deps.stallMs !== undefined ? { stallMs: deps.stallMs } : {}),
        ...(deps.fetch ? { fetch: deps.fetch } : {}),
    }),
    replayKey: (route) => chatgptReplayKey(route.model),
    // The plan lists each model's context window; without a sign-in file there is no plan to ask.
    async reportedWindow(route, deps) {
        if (!deps.chatgptAuthPath)
            return undefined;
        const listed = await signIn(deps)
            .models(REQUEST_MS.modelProbe)
            .catch(() => undefined);
        // What the plan reports, else what the catalog lists for the model.
        return (listed?.find((model) => model.id === route.model)?.contextWindow ??
            modelInfo("chatgpt", route.model)?.context);
    },
    windowFromPlan: true,
    // The plan's route takes no sampling; its models can be asked to reason less.
    sampling: () => ({ thinking: {}, plain: {}, canSkipThinking: true }),
    limits: (route) => catalogLimits("chatgpt", route.model),
};
const openAICompatible = {
    client: (route, deps) => openAICompatibleClient({
        baseURL: route.baseURL,
        model: route.model,
        thinkingSwitch: route.thinking,
        ...(deps.stallMs !== undefined ? { stallMs: deps.stallMs } : {}),
        ...(route.apiKey ? { apiKey: route.apiKey } : {}),
        ...(deps.fetch ? { fetch: deps.fetch } : {}),
    }),
    replayKey: compatibleReplayKey,
    reportedWindow: (route, deps) => serverContextWindow({
        baseURL: route.baseURL,
        model: route.model,
        ...(route.apiKey ? { apiKey: route.apiKey } : {}),
        ...(deps.fetch ? { fetch: deps.fetch } : {}),
    }),
    windowFromPlan: false,
    // A server's thinking can be switched off only through its chat template.
    sampling: (route) => ({ ...route.sampling, canSkipThinking: route.thinking === "chat-template" }),
    limits: () => ({}),
};
const hosted = {
    client: (route, deps) => hostedClient(route, {
        ...(deps.stallMs !== undefined ? { stallMs: deps.stallMs } : {}),
        ...(deps.fetch ? { fetch: deps.fetch } : {}),
    }),
    replayKey: hostedReplayKey,
    // A hosted model's window is what the catalog lists for it.
    reportedWindow: async (route) => modelInfo(route.provider, route.model)?.context,
    windowFromPlan: false,
    // Nothing is sampled; a step without thinking reasons at the model's least.
    sampling: () => ({ thinking: {}, plain: {}, canSkipThinking: true }),
    limits: (route) => catalogLimits(route.provider, route.model),
};
/** The provider serving `route`. */
export function providerOf(route) {
    switch (route.provider) {
        case "chatgpt":
            return bound(chatgpt, route);
        case "openai-compatible":
            return bound(openAICompatible, route);
        default:
            return bound(hosted, route);
    }
}
function bound(definition, route) {
    return {
        client: (deps) => {
            const client = definition.client(route, deps);
            // The route's own key, and every key the settings know (read each time: one stored while the
            // session runs joins the list).
            const own = "apiKey" in route && route.apiKey ? [route.apiKey] : [];
            return scrubbingSecrets(client, () => [...own, ...(deps.secrets ?? [])]);
        },
        replayKey: definition.replayKey(route),
        reportedWindow: (deps) => definition.reportedWindow(route, deps),
        windowFromPlan: definition.windowFromPlan,
        sampling: definition.sampling(route),
        limits: definition.limits(route),
    };
}
function signIn(deps) {
    if (!deps.chatgptAuthPath)
        throw new Error("a ChatGPT model needs the sign-in's file");
    return new ChatGPTAuth({ path: deps.chatgptAuthPath, ...(deps.fetch ? { fetch: deps.fetch } : {}) });
}
//# sourceMappingURL=providers.js.map