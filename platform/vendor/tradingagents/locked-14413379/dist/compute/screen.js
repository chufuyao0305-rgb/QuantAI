// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * A sector's companies ranked by one statement line: by its value, or by its change from the year before.
 * Values are compared only within one unit (the sector's most common), companies are matched across years
 * by CIK, and a change is given only between years of about the same length with a positive base.
 */
import { daysBetween } from "../contracts/index.js";
import { SCREEN } from "../contracts/limits.js";
export function screenOf(input) {
    const { current } = input;
    const valued = current.filter((row) => row.value !== null);
    // The unit most of the sector reports in is the one ranked; the others are listed apart.
    const groups = new Map();
    for (const row of valued) {
        const key = row.unit_group ?? "unknown";
        groups.set(key, [...(groups.get(key) ?? []), row]);
    }
    const [main, ...others] = [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
    const ends = valued.flatMap((row) => (row.period_end ? [row.period_end] : [])).sort();
    const usual = mostCommon(ends.map((end) => end.slice(0, 7)));
    const priorBy = new Map();
    for (const row of input.prior ?? [])
        for (const cik of row.ciks)
            priorBy.set(cik, row);
    const rows = (main?.[1] ?? []).map((row) => {
        const before = row.ciks.map((cik) => priorBy.get(cik)).find(Boolean);
        const change = changeOf(row, before, main?.[0] ?? "");
        return {
            name: row.name ?? "unnamed",
            symbol: row.symbols[0]
                ? `${row.symbols[0]}${row.symbols.length > 1 ? ` +${row.symbols.length - 1}` : ""}`
                : null,
            value: row.value,
            period_end: row.period_end,
            off_calendar: Boolean(usual && row.period_end && Math.abs(days(`${usual}-15`, row.period_end)) > SCREEN.offCalendarDays),
            derived: row.derivation && row.derivation !== "filed" ? row.derivation : null,
            ...change,
            accession: row.accession,
        };
    });
    const key = (row) => (input.rankBy === "change" ? row.change_pct : row.value);
    const pool = rows.filter((row) => key(row) !== null);
    const excluded = new Map();
    for (const row of rows) {
        if (key(row) === null)
            excluded.set(row.no_change_because ?? "no change", (excluded.get(row.no_change_because ?? "no change") ?? 0) + 1);
    }
    const ranked = pool
        .sort((a, b) => (key(a) - key(b)) * (input.order === "desc" ? -1 : 1))
        .slice(0, input.top);
    const missing = new Map();
    for (const row of current) {
        if (row.value === null)
            missing.set(row.missing_because ?? "not served", (missing.get(row.missing_because ?? "not served") ?? 0) + 1);
    }
    return {
        unit: main?.[1][0]?.unit ?? null,
        in_unit: rows.length,
        eligible: pool.length,
        not_eligible: [...excluded.entries()].map(([reason, companies]) => ({ reason, companies })),
        ranked,
        other_units: others.slice(0, 5).map(([, members]) => ({
            unit: members[0]?.unit ?? "unknown",
            companies: members.length,
            examples: members.slice(0, 3).map((row) => row.name ?? "unnamed"),
        })),
        read: current.length,
        with_value: valued.length,
        without_value: [...missing.entries()].map(([reason, companies]) => ({ reason, companies })),
        derived: rows.filter((row) => row.derived).length,
        off_calendar: rows.filter((row) => row.off_calendar).length,
        usual_end: usual,
        first_end: ends[0] ?? null,
        last_end: ends.at(-1) ?? null,
    };
}
function changeOf(row, before, group) {
    const none = (why, prior = null) => ({
        prior,
        change: null,
        change_pct: null,
        no_change_because: why,
    });
    if (!before || before.value === null)
        return none("prior year missing");
    if (before.unit_group !== group)
        return none("prior year in another unit");
    // A balance-sheet value is a date's, with no span: two year ends compare as they are.
    const instants = !row.period_start && !before.period_start;
    const length = (r) => r.period_start && r.period_end ? days(r.period_start, r.period_end) : undefined;
    const now = length(row);
    const then = length(before);
    if (!instants && (now === undefined || then === undefined || Math.abs(now - then) > SCREEN.lengthDays)) {
        return none("the two years are not of the same length", before.value);
    }
    const change = row.value - before.value;
    if (before.value <= 0)
        return { prior: before.value, change, change_pct: null, no_change_because: "prior year not positive" };
    return {
        prior: before.value,
        change,
        change_pct: Number(((change / before.value) * 100).toFixed(2)),
        no_change_because: null,
    };
}
function mostCommon(values) {
    const counts = new Map();
    for (const value of values)
        counts.set(value, (counts.get(value) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}
function days(from, to) {
    return daysBetween(from.slice(0, 10), to.slice(0, 10));
}
//# sourceMappingURL=screen.js.map