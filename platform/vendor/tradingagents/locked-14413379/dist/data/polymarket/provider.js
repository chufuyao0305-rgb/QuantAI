export function polymarketProvider(client) {
    return {
        name: "Polymarket",
        capabilities: { predictionMarkets: { search: (topic, now, call) => client.search(topic, now, call) } },
    };
}
//# sourceMappingURL=provider.js.map