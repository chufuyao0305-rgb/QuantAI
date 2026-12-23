import { displayNumber, displayPercent, oneLine, shortened } from "./tool-text.js";
/** Rows a preview carries at most; how many more there are is said. */
export const PREVIEW_ROWS = 3;
/** Characters a cell keeps at most: more than any row shows, so the terminal still cuts it to fit. */
export const PREVIEW_CELL_CHARS = 160;
/** A preview hint for the payloads of `schema` (a tool's output, or one form of it). */
export function hint(schema, spec) {
    return { schema, hint: spec };
}
/**
 * The preview of a result: from the first of `specs` whose schema the payload fits; for a tool without
 * hints, from the lines of `text` (the body the model reads, its head left out) that start a line and say
 * more than `summary`. Undefined when neither gives a row (the summary alone). `year`: the current year,
 * which dates in it leave out.
 */
export function previewOf(payload, { specs = [], text = "", summary = "", year, }) {
    for (const spec of specs) {
        if (!spec.schema.safeParse(payload).success)
            continue;
        const preview = fromHint(payload, spec.hint, year);
        if (preview)
            return capped(preview);
    }
    if (specs.length)
        return undefined;
    const fallback = fromText(text, summary);
    return fallback && capped(fallback);
}
/** Each cell within `PREVIEW_CELL_CHARS`, cut between characters as people see them. */
function capped(preview) {
    return {
        ...preview,
        rows: preview.rows.map((row) => row.map((cell) => shortened(cell, PREVIEW_CELL_CHARS))),
    };
}
function fromHint(payload, spec, year) {
    const replaces = spec.replacesSummary ? { replacesSummary: true } : {};
    if ("list" in spec) {
        const listed = at(payload, spec.list);
        const items = Array.isArray(listed) ? listed : [];
        const records = items.filter((item) => !!item && typeof item === "object" && !(spec.except && spec.except in item));
        if (!records.length)
            return undefined;
        const fields = spec.fields;
        const rows = records.slice(0, PREVIEW_ROWS).map((record) => {
            const unit = spec.unit === undefined ? undefined : at(record, spec.unit);
            return fields.map((cell) => cellText(record, cell, year, typeof unit === "string" ? unit : undefined));
        });
        return withMore({ rows, right: rightColumns(records, fields), ...replaces }, records.length);
    }
    if ("record" in spec) {
        const fields = spec.record;
        const row = fields.map((cell) => cellText(payload, cell, year)).filter(Boolean);
        return row.length ? { rows: [row], ...replaces } : undefined;
    }
    const shown = (value) => spec.series.levels ? displayPercent(value, { level: true }) : displayNumber(value);
    const dates = payload[spec.series.dates];
    const values = payload[spec.series.values];
    const known = values.flatMap((value, index) => typeof value === "number" && Number.isFinite(value) ? [{ value, date: dates[index] }] : []);
    const first = known[0];
    const last = known.at(-1);
    if (!first || !last)
        return undefined;
    const numbers = known.map((one) => one.value);
    const change = spec.series.change === "difference"
        ? signed(last.value - first.value)
        : first.value !== 0
            ? displayPercent(((last.value - first.value) / Math.abs(first.value)) * 100, { signed: true })
            : "";
    const row = [
        `${dateText(first.date, year)} to ${dateText(last.date, year)}`,
        `${shown(first.value)} to ${shown(last.value)}`,
        change,
        `low ${shown(Math.min(...numbers))}`,
        `high ${shown(Math.max(...numbers))}`,
    ].filter(Boolean);
    return { rows: [row], ...replaces };
}
/** The first lines of `text` that start at its margin, without the summary's line; then how many more. */
function fromText(text, summary) {
    const said = oneLine(summary);
    const lines = text
        .split("\n")
        .filter((line) => line.trim() !== "" && !/^\s/.test(line) && !JSONISH.test(line))
        .map((line) => oneLine(line))
        .filter((line) => line !== said);
    if (!lines.length)
        return undefined;
    return withMore({ rows: lines.slice(0, PREVIEW_ROWS).map((line) => [line]) }, lines.length);
}
/**
 * A line of data written for the model as JSON ({"maturity":"1M",...}, or a field holding it): no preview
 * for people. A result whose text is all such lines shows its summary alone.
 */
const JSONISH = /^(?:-\s*)?(?:\([\w ]+\)\s*)?(?:[A-Za-z_][\w .-]*:\s*)?(?:\{"|\{\}|\[\{|\["|\[\]|\[-?\d)/;
function withMore(preview, total) {
    return total > preview.rows.length ? { ...preview, more: total - preview.rows.length } : preview;
}
/** The columns written as numbers in every record that has them: right-aligned. */
function rightColumns(records, cells) {
    const right = cells.flatMap((cell, index) => {
        // A range ("day 137.90 to 143.05") reads from the left; so do dates and text.
        if (typeof cell !== "string" && ("range" in cell || cell.as === "date" || cell.as === "text"))
            return [];
        const path = typeof cell === "string" ? cell : cell.field;
        const values = records
            .map((record) => at(record, path))
            .filter((value) => value !== null && value !== undefined);
        return values.length && values.every((value) => typeof value === "number") ? [index] : [];
    });
    return right.length ? right : undefined;
}
/** `unit`: the kind of unit the record states its values in, when it does. */
function cellText(record, cell, year, unit) {
    if (typeof cell === "string")
        return valueText(at(record, cell), undefined, year);
    const label = cell.label ? `${cell.label} ` : "";
    if ("range" in cell) {
        const [from, to] = cell.range.map((path) => valueText(at(record, path), cell.as, year, unit));
        return from && to ? `${label}${from} to ${to}` : "";
    }
    const value = valueText(at(record, cell.field), cell.as, year, unit);
    return value ? `${label}${value}` : "";
}
/** The value at `path`: a field, or a field of a nested record. */
function at(record, path) {
    return path
        .split(".")
        .reduce((value, key) => value && typeof value === "object" ? value[key] : undefined, record);
}
/** A date as payloads give it: ISO, a time after it or not, its weekday before it or not ("Friday 2026-11-06"). */
const ISO_DATE = /^(?:[A-Z][a-z]+ )?(\d{4})-(\d{2})-(\d{2})/;
/**
 * Units in which a value is a percent: the value's own, or the unit its change is stated in (percentage
 * points are the change of a percent value).
 */
const PERCENT_UNITS = new Set(["percent", "percentage_points"]);
function valueText(value, as, year, unit) {
    if (value === null || value === undefined)
        return "";
    if (typeof value === "number") {
        if (!Number.isFinite(value))
            return "";
        if (as === "percent")
            return displayPercent(value);
        if (as === "signed")
            return displayPercent(value, { signed: true });
        if (as === "level" || (as === "unit" && unit !== undefined && PERCENT_UNITS.has(unit)))
            return displayPercent(value, { level: true });
        if (as === "delta")
            return `${value > 0 ? "+" : ""}${displayNumber(value)}`;
        return displayNumber(value);
    }
    if (typeof value === "string") {
        // Our instrument lines name it, then its key and venue in parentheses: the name says enough here.
        if (as === "instrument")
            return oneLine(value.replace(/\s*\([^()]*\)\s*$/, ""));
        if (as === "date" || (as === undefined && ISO_DATE.test(value)))
            return dateText(value, year);
        return oneLine(value);
    }
    if (typeof value === "boolean")
        return value ? "yes" : "no";
    return "";
}
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** An ISO date as "Nov 21", with its year when it is not `year`'s. */
export function dateText(value, year) {
    const match = typeof value === "string" ? ISO_DATE.exec(value) : null;
    if (!match)
        return typeof value === "string" ? oneLine(value) : "";
    const [, y, m, d] = match;
    const day = `${MONTHS[Number(m) - 1]} ${Number(d)}`;
    return Number(y) === year ? day : `${day} ${y}`;
}
/** A difference with its sign: "+0.13", "-0.13" (a rate's change, in its own units). */
function signed(value) {
    const shown = displayNumber(value);
    return value > 0 ? `+${shown}` : shown;
}
//# sourceMappingURL=preview.js.map