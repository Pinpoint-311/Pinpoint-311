/**
 * Free-text search over a request: ID, category, address and description.
 *
 * It was a plain substring test, so a resident who typed "17 Slayback Drive"
 * found nothing: the address is stored the way the geocoder writes it,
 * "17 Slayback Dr". People type the long form, the short form, with or without
 * commas and in any order, so both sides are reduced to the same words first:
 *
 *   - lower case, accents and punctuation dropped ("St." = "St" = "st");
 *   - street-type and direction words folded to one spelling ("Drive" = "Dr",
 *     "Avenue" = "Ave", "North" = "N", "Route" = "Rt" = "Rte");
 *   - every word of the query must appear somewhere, in any order, so
 *     "varsity 219" finds "219 Varsity Ave";
 *   - the last word may be unfinished ("Slayback Dri" while still typing).
 */

const FOLD: Record<string, string> = {
    street: 'st', str: 'st',
    avenue: 'ave', av: 'ave', avn: 'ave',
    road: 'rd',
    drive: 'dr', drv: 'dr',
    lane: 'ln',
    court: 'ct',
    place: 'pl',
    boulevard: 'blvd', blv: 'blvd',
    terrace: 'ter', terr: 'ter',
    circle: 'cir',
    parkway: 'pkwy', pky: 'pkwy',
    highway: 'hwy',
    route: 'rt', rte: 'rt',
    square: 'sq',
    trail: 'trl',
    way: 'way',
    pike: 'pike', turnpike: 'tpke', tpk: 'tpke',
    expressway: 'expy',
    crossing: 'xing',
    north: 'n', south: 's', east: 'e', west: 'w',
    northeast: 'ne', northwest: 'nw', southeast: 'se', southwest: 'sw',
    township: 'twp', mount: 'mt', saint: 'st', fort: 'ft',
    apartment: 'apt', suite: 'ste',
};

export function searchWords(text: string | null | undefined): string[] {
    return (text || '')
        .normalize('NFKD').replace(/[̀-ͯ]/g, '')
        .toLowerCase()
        .replace(/[^\p{L}\p{N}-]+/gu, ' ')
        .split(/\s+/)
        .filter(Boolean)
        .map(w => FOLD[w] ?? w);
}

/** True when every word of `query` is found among the words of `fields`. */
export function matchesSearch(query: string, fields: Array<string | null | undefined>): boolean {
    const q = searchWords(query);
    if (!q.length) return true;
    const hay = fields.flatMap(searchWords);
    const joined = ' ' + hay.join(' ') + ' ';
    return q.every((word, i) => {
        const last = i === q.length - 1;
        // Whole words, so "st" does not match inside "west"; an ID fragment
        // ("req-2026") or the word being typed may be a prefix.
        if (hay.includes(word)) return true;
        if (last || word.includes('-')) {
            // A half-typed long form ("Dri" on its way to "Drive") also
            // stands for its short form, which is how the address is stored.
            const forms = [word, ...Object.keys(FOLD).filter(k => k.startsWith(word)).map(k => FOLD[k])];
            if (hay.some(h => forms.some(f => h.startsWith(f)))) return true;
        }
        return word.length >= 4 && joined.includes(word);
    });
}
