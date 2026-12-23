// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * The Tauric market-data client. Requests and answers are typed from the pinned part of the data
 * document (schema.generated.ts from openapi.json); the shared transport checks each answer against it.
 */
import { DataError } from "../errors.js";
import { SOURCE, TauricTransport, within } from "./transport.js";
export class TauricClient {
    transport;
    http;
    constructor(options) {
        this.transport = new TauricTransport(options);
        this.http = this.transport.client();
    }
    quote(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/quote", { path: { symbol } }, call);
    }
    /** Up to 50 instruments' quotes in one request, each key's quote or why it has none, in the order sent. */
    quotes(instruments, { signal } = {}) {
        return this.transport.guarded(() => this.transport.read("data", "post", "/v1/quotes", () => this.http.POST("/v1/quotes", { body: { instruments }, ...within(signal) })));
    }
    history(symbol, query = {}, call = {}) {
        return this.get("/v1/securities/{symbol}/history", { path: { symbol }, query }, call);
    }
    technicals(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/technicals", { path: { symbol } }, call);
    }
    /** Reference series (macro indicators, rates, indices) matching a search, best match first. */
    series(query = {}, call = {}) {
        return this.get("/v1/series", { query }, call);
    }
    /** A value series' ended periods, as known at `known_at` when given. */
    observations(key, query = {}, call = {}) {
        return this.get("/v1/series/{key}/observations", { path: { key }, query }, call);
    }
    /** Instruments matching a search by key, symbol, name or code, best match first. */
    instruments(query, call = {}) {
        return this.get("/v1/instruments", { query }, call);
    }
    /** A futures root's continuous front-month series ("XNYM:CL" or "CL"). */
    futuresQuote(root, call = {}) {
        return this.get("/v1/futures/{root}/continuous/quote", { path: { root } }, call);
    }
    futuresHistory(root, query, call = {}) {
        return this.get("/v1/futures/{root}/continuous/history", { path: { root }, query }, call);
    }
    futuresTechnicals(root, call = {}) {
        return this.get("/v1/futures/{root}/continuous/technicals", { path: { root } }, call);
    }
    fxQuote(pair, call = {}) {
        return this.get("/v1/fx/{pair}/quote", { path: { pair } }, call);
    }
    /** ECB reference rates of a currency pair, by publication day. */
    fxReferenceRates(pair, query, call = {}) {
        return this.get("/v1/fx/{pair}/reference-rates", { path: { pair }, query }, call);
    }
    cryptoQuote(pair, call = {}) {
        return this.get("/v1/crypto/pairs/{pair}/quote", { path: { pair } }, call);
    }
    cryptoHistory(pair, query, call = {}) {
        return this.get("/v1/crypto/pairs/{pair}/history", { path: { pair }, query }, call);
    }
    /** A reference series' definition with its latest quote (a price series) or value (a value series). */
    seriesLatest(key, call = {}) {
        return this.get("/v1/series/{key}", { path: { key } }, call);
    }
    seriesHistory(key, query, call = {}) {
        return this.get("/v1/series/{key}/history", { path: { key }, query }, call);
    }
    seriesTechnicals(key, call = {}) {
        return this.get("/v1/series/{key}/technicals", { path: { key } }, call);
    }
    /** One market view's answer, checked against the pinned document for its route. */
    marketView(path, query, call = {}) {
        return this.get(path, { query }, call);
    }
    securityAnalyst(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/analyst", { path: { symbol } }, call);
    }
    securityCalendar(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/calendar", { path: { symbol } }, call);
    }
    institutionalHolders(symbol, query, call = {}) {
        return this.get("/v1/securities/{symbol}/institutional-holders", { path: { symbol }, query }, call);
    }
    securityDigest(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/digest", { path: { symbol } }, call);
    }
    marketDigest(call = {}) {
        return this.get("/v1/digests/market", {}, call);
    }
    thesis(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/thesis", { path: { symbol } }, call);
    }
    themes(call = {}) {
        return this.get("/v1/themes", { query: { limit: 10 } }, call);
    }
    research(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/research", { path: { symbol } }, call);
    }
    equityFinancials(query, call = {}) {
        return this.get("/v1/markets/equity/financials", { query }, call);
    }
    corporateActions(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/corporate-actions", { path: { symbol } }, call);
    }
    /** One statement's lines per period (`statement=`, strict view, latest assertions). */
    async statement(symbol, query, call = {}) {
        const answer = await this.get("/v1/securities/{symbol}/financials", { path: { symbol }, query: { ...query, view: "continuity" } }, call);
        // The route answers concept reads in other forms; a statement read must come back as one, across
        // successions (the continuity view).
        if (!("statement" in answer) || answer.view !== "continuity") {
            throw new DataError("unavailable", "Tauric answered the statement request in another form.", {
                source: SOURCE,
            });
        }
        return answer;
    }
    profile(symbol, call = {}) {
        return this.get("/v1/securities/{symbol}/profile", { path: { symbol } }, call);
    }
    async filings(symbol, query = {}, call = {}) {
        const answer = await this.get("/v1/securities/{symbol}/filings", { path: { symbol }, query: { ...query, view: "continuity" } }, call);
        // Filings are read across successions (the continuity view): a successor's history includes its
        // predecessors' filings, each with its own filer.
        if (answer.view !== "continuity") {
            throw new DataError("unavailable", "Tauric answered the filings request in another form.", {
                source: SOURCE,
            });
        }
        return answer;
    }
    filingSection(path, query = {}, call = {}) {
        return this.get("/v1/securities/{symbol}/filings/{accession}/sections/{section}", { path, query }, call);
    }
    insider(symbol, query = {}, call = {}) {
        return this.get("/v1/securities/{symbol}/insider-transactions", { path: { symbol }, query }, call);
    }
    news(query = {}, call = {}) {
        return this.get("/v1/news", { query }, call);
    }
    newsArticle(id, call = {}) {
        return this.get("/v1/news/{article_id}", { path: { article_id: id } }, call);
    }
    searchNews(query, call = {}) {
        return this.get("/v1/news/search", { query }, call);
    }
    /**
     * One published GET, with path and query parameters as the route names them. The answer is checked
     * against the pinned document for that route, so its declared type is what it holds.
     */
    get(path, params, { signal }) {
        return this.transport.guarded(() => this.transport.read("data", "get", path, () => this.http.GET(path, { params, ...within(signal) })));
    }
}
//# sourceMappingURL=client.js.map