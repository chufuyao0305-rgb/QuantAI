/** Codes whose message tells the state of a listing now (a delisting, the end of coverage). */
export const LISTING_STATE_CODES = new Set(["delisted"]);
export class DataError extends Error {
    kind;
    details;
    name = "DataError";
    constructor(kind, message, details) {
        super(message);
        this.kind = kind;
        this.details = details;
    }
}
//# sourceMappingURL=errors.js.map