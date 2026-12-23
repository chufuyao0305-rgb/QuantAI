/**
 * A message for a request it was not written for (another provider or model): without the data its
 * provider attached, to the message or its parts, and without its reasoning, which only that model may be
 * shown again.
 */
export function withoutReplay(message, { keepReasoning = false } = {}) {
    if (message.role !== "assistant")
        return message;
    return {
        role: "assistant",
        parts: message.parts
            // A model that needs every turn's reasoning back keeps its text; what a provider signed goes.
            .filter((part) => keepReasoning || part.type !== "reasoning")
            .map((part) => {
            if (!part.replay)
                return part;
            const { replay: _, ...rest } = part;
            return rest;
        }),
    };
}
/** Providers reached with an API key at their own endpoint; Tauric's key also serves its data. */
export const HOSTED_PROVIDERS = [
    "tauric",
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "openrouter",
];
/**
 * Who serves the model: a hosted API, a ChatGPT plan signed in to, or an OpenAI-compatible server. In the
 * order they are offered: Tauric first, then the hosted ones, then a server of one's own.
 */
export const PROVIDER_IDS = [
    "tauric",
    "chatgpt",
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "openrouter",
    "openai-compatible",
];
/** How much a model reasons, least first; `provider-default` leaves it to the provider. */
export const REASONING_LEVELS = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];
/**
 * A server's address as a key and replay data are bound to it: origin and path, without a query, a
 * fragment or a trailing slash.
 */
export function endpointOf(baseURL) {
    try {
        const url = new URL(baseURL);
        return `${url.origin}${url.pathname.replace(/\/+$/, "")}`;
    }
    catch {
        return baseURL;
    }
}
//# sourceMappingURL=model.js.map