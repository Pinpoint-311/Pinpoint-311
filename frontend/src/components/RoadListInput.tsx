import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Check, Plus, Ruler, SignpostBig, X } from 'lucide-react';

import { api } from '../services/api';
import { useOptionalAnnounce } from './liveAnnounce';
import RoadCombobox from './RoadCombobox';

/**
 * Pick roads for a routing rule, from the roads this town actually has.
 *
 * The old control was a bare textarea of comma-separated names. A clerk typed
 * "County Route 516" from memory while the road data called it "Cranbury Rd",
 * the rule matched nothing, and it failed silently forever -- no error, no
 * warning, just a jurisdiction rule that never fired.
 *
 * Suggestions come from the town's own road table, so whatever is picked is
 * guaranteed to match at runtime. Free text is still allowed, because the road
 * table may not be seeded yet and a clerk should never be blocked by our data;
 * it is just marked as unverified so they can see the difference.
 */

interface RoadOption {
    name: string;
    ref: string | null;
    segments: number;
}

interface RoadListInputProps {
    /** Comma-separated, matching how routing_config stores these. */
    value: string;
    onChange: (value: string) => void;
    label: string;
    hint?: string;
    tone?: 'danger' | 'success';
    id?: string;
}

const splitRoads = (value: string): string[] =>
    value.split(',').map(part => part.trim()).filter(Boolean);

/** "Oak Rd (Elm St to Route 10)" -> its parts. The backend's
 *  road_matching._split_limits reads the same shape. */
export function parseRoadEntry(entry: string): { name: string; from: string; to: string } {
    const text = entry.trim();
    const open = text.indexOf('(');
    if (open < 1 || !text.endsWith(')') || text.indexOf('(', open + 1) !== -1) {
        return { name: text, from: '', to: '' };
    }
    const name = text.slice(0, open).trim();
    let inner = text.slice(open + 1, -1).trim();
    inner = inner.replace(/^(from|between)\s+/i, '');
    const words = inner.split(/\s+/);
    const seps = new Set(['to', 'and', 'thru', 'through', '-', '–', '—']);
    for (let i = 1; i < words.length - 1; i++) {
        if (seps.has(words[i].toLowerCase())) {
            return { name, from: words.slice(0, i).join(' '), to: words.slice(i + 1).join(' ') };
        }
    }
    return { name: text, from: '', to: '' };
}

export function formatRoadEntry(name: string, from: string, to: string): string {
    const f = from.trim();
    const t = to.trim();
    return f && t ? `${name.trim()} (${f} to ${t})` : name.trim();
}

export default function RoadListInput({
    value, onChange, label, hint, tone = 'danger', id,
}: RoadListInputProps) {
    const roads = splitRoads(value);
    const [query, setQuery] = useState('');
    const [options, setOptions] = useState<RoadOption[]>([]);
    const announce = useOptionalAnnounce();

    /* The suggestion list appearing, changing length or emptying is a silent
       visual event: aria-expanded says a popup exists, never how much is in it. */
    useEffect(() => {
        if (!query.trim()) return;
        announce(options.length
            ? `${options.length} road${options.length === 1 ? '' : 's'} found. Use the arrow keys to review.`
            : 'No matching roads.');
    }, [options, query, announce]);
    const [open, setOpen] = useState(false);
    const [dataAvailable, setDataAvailable] = useState<boolean | null>(null);
    const [knownNames, setKnownNames] = useState<Set<string>>(new Set());
    const [activeIndex, setActiveIndex] = useState(-1);
    const containerRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);
    const searchSeq = useRef(0);

    const accent = tone === 'danger' ? 'text-red-300' : 'text-emerald-300';
    
    // Verify roads in list against searchRoads API
    useEffect(() => {
        roads.forEach(entry => {
            const road = parseRoadEntry(entry).name;
            const low = road.toLowerCase();
            if (!knownNames.has(low)) {
                api.searchRoads(road).then(res => {
                    if (res.roads.some(r => r.name.toLowerCase() === low || r.name.toLowerCase().includes(low))) {
                        setKnownNames(prev => new Set(prev).add(low));
                    }
                }).catch(() => {});
            }
        });
    }, [roads]);

    const listboxId = `${id || 'roadlist'}-options`;

    // Pull a first page on mount purely to learn whether road data exists at
    // all -- that decides between "no matches" and "we cannot check yet", which
    // are very different messages to show a clerk.
    useEffect(() => {
        let cancelled = false;
        api.searchRoads('')
            .then(result => {
                if (cancelled) return;
                setDataAvailable(result.available);
                setKnownNames(new Set(result.roads.map(r => r.name.toLowerCase())));
            })
            .catch(() => !cancelled && setDataAvailable(false));
        return () => { cancelled = true; };
    }, []);

    useEffect(() => {
        if (!query.trim()) { setOptions([]); return; }
        const seq = ++searchSeq.current;
        const timer = setTimeout(() => {
            api.searchRoads(query)
                .then(result => {
                    // Discard a slower earlier keystroke's results.
                    if (seq !== searchSeq.current) return;
                    setOptions(result.roads);
                    setActiveIndex(result.roads.length ? 0 : -1);
                    setKnownNames(prev => {
                        const next = new Set(prev);
                        result.roads.forEach(r => next.add(r.name.toLowerCase()));
                        return next;
                    });
                })
                .catch(() => seq === searchSeq.current && setOptions([]));
        }, 180);
        return () => clearTimeout(timer);
    }, [query]);

    useEffect(() => {
        const onDocumentClick = (event: MouseEvent) => {
            if (!containerRef.current?.contains(event.target as Node)) setOpen(false);
        };
        document.addEventListener('mousedown', onDocumentClick);
        return () => document.removeEventListener('mousedown', onDocumentClick);
    }, []);

    const addRoad = useCallback((name: string) => {
        const trimmed = name.trim();
        if (!trimmed) return;
        if (roads.some(r => r.toLowerCase() === trimmed.toLowerCase())) {
            setQuery('');
            return;
        }
        onChange([...roads, trimmed].join(', '));
        setQuery('');
        setOptions([]);
        setActiveIndex(-1);
        inputRef.current?.focus();
    }, [roads, onChange]);

    const removeRoadByIndex = (index: number) => {
        const next = roads.filter((_, idx) => idx !== index);
        onChange(next.join(', '));
        if (limiting === index) setLimiting(null);
    };

    /* Limiting a road to a stretch. The cross streets are picked from the
       road data the same way the road is, so "571" or the words in another
       order find the name the data uses -- a limit whose street matches
       nothing silently covers the whole road. */
    const [limiting, setLimiting] = useState<number | null>(null);
    const [limitFrom, setLimitFrom] = useState('');
    const [limitTo, setLimitTo] = useState('');
    const startLimit = (index: number) => {
        const parsed = parseRoadEntry(roads[index]);
        setLimitFrom(parsed.from);
        setLimitTo(parsed.to);
        setLimiting(index);
    };
    const applyLimit = (whole: boolean) => {
        if (limiting === null) return;
        const parsed = parseRoadEntry(roads[limiting]);
        const next = [...roads];
        next[limiting] = whole ? parsed.name : formatRoadEntry(parsed.name, limitFrom, limitTo);
        onChange(next.join(', '));
        setLimiting(null);
    };

    const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
        if (event.key === 'ArrowDown') {
            event.preventDefault();
            setOpen(true);
            setActiveIndex(i => Math.min(i + 1, options.length - 1));
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            setActiveIndex(i => Math.max(i - 1, 0));
        } else if (event.key === 'Enter') {
            event.preventDefault();
            addRoad(activeIndex >= 0 && options[activeIndex] ? options[activeIndex].name : query);
        } else if (event.key === 'Escape') {
            setOpen(false);
        } else if (event.key === 'Backspace' && !query && roads.length) {
            removeRoadByIndex(roads.length - 1);
        }
    };

    // Only claim a road is unrecognised when we actually have data to check
    // against. Warning against an empty table would train clerks to ignore it.
    const isUnverified = (entry: string) => {
        if (dataAvailable !== true || knownNames.size === 0) return false;
        const low = parseRoadEntry(entry).name.toLowerCase().trim();
        if (knownNames.has(low)) return false;
        for (const known of knownNames) {
            if (known.includes(low) || low.includes(known)) return false;
        }
        return true;
    };

    return (
        <div className="space-y-2" ref={containerRef}>
            <label htmlFor={id} className={`block text-sm font-medium ${accent}`}>{label}</label>

            <div className="rounded-xl bg-white/[0.06] border border-white/15 focus-within:border-primary-400 focus-within:ring-2 focus-within:ring-primary-400 transition-colors px-2.5 py-2">
                {roads.length > 0 && (
                    <ul className="flex flex-wrap gap-1.5 mb-2" aria-label={`${label} selections`}>
                        {roads.map((name, index) => {
                            const parsed = parseRoadEntry(name);
                            return (
                            <li key={`${name}-${index}`}>
                                <span className="inline-flex items-center gap-1.5 rounded-lg bg-white/10 border border-white/15 pl-2.5 pr-1 py-1 text-sm text-white">
                                    <SignpostBig className="w-3.5 h-3.5 text-white/40" aria-hidden="true" />
                                    {parsed.name}
                                    {parsed.from && (
                                        <span className="text-white/60">· {parsed.from} to {parsed.to}</span>
                                    )}
                                    {isUnverified(name) && (
                                        <AlertTriangle
                                            className="w-3.5 h-3.5 text-amber-400"
                                            aria-label="Not found in this town's road data"
                                        />
                                    )}
                                    <button
                                        type="button"
                                        onClick={() => startLimit(index)}
                                        aria-label={parsed.from ? `Change the stretch of ${parsed.name}` : `Limit ${parsed.name} to a stretch`}
                                        title="Limit to a stretch between two cross streets"
                                        className="p-1 rounded hover:bg-white/15 text-white/50 hover:text-white transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400"
                                    >
                                        <Ruler className="w-3 h-3" aria-hidden="true" />
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => removeRoadByIndex(index)}
                                        aria-label={`Remove ${name}`}
                                        className="p-1 rounded hover:bg-white/15 text-white/50 hover:text-white transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400"
                                    >
                                        <X className="w-3 h-3" aria-hidden="true" />
                                    </button>
                                </span>
                            </li>
                            );
                        })}
                    </ul>
                )}

                {limiting !== null && roads[limiting] && (
                    <div className="mb-2 rounded-lg border border-white/15 bg-black/20 p-2.5" role="group"
                        aria-label={`Stretch of ${parseRoadEntry(roads[limiting]).name}`}>
                        <p className="text-xs text-white/70 mb-2">
                            Only the part of <strong className="text-white">{parseRoadEntry(roads[limiting]).name}</strong> between
                            two cross streets. Either order works.
                        </p>
                        <div className="flex flex-col sm:flex-row gap-2">
                            <RoadCombobox label="From" value={limitFrom} onChange={setLimitFrom}
                                placeholder="e.g. 571" exclude={parseRoadEntry(roads[limiting]).name} />
                            <RoadCombobox label="To" value={limitTo} onChange={setLimitTo}
                                placeholder="e.g. New Village Rd" exclude={parseRoadEntry(roads[limiting]).name} />
                        </div>
                        <div className="flex flex-wrap gap-2 mt-2">
                            <button type="button" onClick={() => applyLimit(false)}
                                disabled={!limitFrom.trim() || !limitTo.trim()}
                                className="px-3 py-1.5 rounded-lg bg-primary-600 text-white text-sm disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400">
                                Apply stretch
                            </button>
                            <button type="button" onClick={() => applyLimit(true)}
                                className="px-3 py-1.5 rounded-lg bg-white/10 text-white text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400">
                                Whole road
                            </button>
                            <button type="button" onClick={() => setLimiting(null)}
                                className="px-3 py-1.5 rounded-lg text-white/70 text-sm hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400">
                                Cancel
                            </button>
                        </div>
                    </div>
                )}

                <div className="relative">
                    <input
                        id={id}
                        ref={inputRef}
                        type="text"
                        role="combobox"
                        aria-expanded={open && options.length > 0}
                        aria-controls={listboxId}
                        aria-autocomplete="list"
                        aria-describedby={hint ? `${id}-hint` : undefined}
                        aria-activedescendant={activeIndex >= 0 ? `${listboxId}-${activeIndex}` : undefined}
                        value={query}
                        onChange={e => { setQuery(e.target.value); setOpen(true); }}
                        onFocus={() => setOpen(true)}
                        onKeyDown={onKeyDown}
                        placeholder={roads.length ? 'Add another road…' : 'Start typing a road name…'}
                        className="w-full bg-transparent text-white placeholder-white/30 px-1 py-1.5 focus:outline-none"
                    />

                    {open && options.length > 0 && (
                        <ul
                            id={listboxId}
                            role="listbox"
                            aria-label="Matching roads"
                            className="absolute z-30 left-0 right-0 mt-1 max-h-64 overflow-auto rounded-xl border border-white/15 bg-slate-900/95 backdrop-blur-xl shadow-2xl shadow-black/40 py-1"
                        >
                            {options.map((option, index) => {
                                const already = roads.some(r => r.toLowerCase() === option.name.toLowerCase());
                                return (
                                    /* The option used to wrap a <button>. ARIA prohibits
                                       interactive descendants inside role="option": it
                                       added a tab stop per suggestion, and the button
                                       stealing focus desynchronised the combobox's
                                       aria-activedescendant, so the listbox highlight and
                                       what the screen reader was reading drifted apart.
                                       The <li> is the option, and the combobox above keeps
                                       the focus and the keys, as the pattern intends. */
                                    <li
                                        key={`${option.name}-${option.ref ?? ''}`}
                                        id={`${listboxId}-${index}`}
                                        role="option"
                                        aria-selected={index === activeIndex}
                                        onMouseEnter={() => setActiveIndex(index)}
                                        onMouseDown={(e) => { e.preventDefault(); addRoad(option.name); }}
                                        className={`cursor-pointer px-3 py-2 flex items-center justify-between gap-3 transition-colors ${
                                            index === activeIndex ? 'bg-white/10' : 'hover:bg-white/[0.06]'
                                        }`}
                                    >
                                        <span className="min-w-0">
                                            <span className="block text-sm text-white truncate">{option.name}</span>
                                            <span className="block text-[11px] text-white/60">
                                                {option.ref ? `${option.ref} · ` : ''}
                                                {option.segments} segment{option.segments === 1 ? '' : 's'}
                                                {already ? ' · already added' : ''}
                                            </span>
                                        </span>
                                        {already
                                            ? <Check className="w-4 h-4 text-emerald-400 shrink-0" aria-hidden="true" />
                                            : <Plus className="w-4 h-4 text-white/30 shrink-0" aria-hidden="true" />}
                                    </li>
                                );
                            })}
                        </ul>
                    )}
                </div>
            </div>

            {hint && <p id={`${id}-hint`} className="text-xs text-white/60">{hint}</p>}

            {dataAvailable === false && (
                <p className="text-xs text-amber-300/80">
                    Road data hasn&apos;t been loaded for this town yet, so names can&apos;t be
                    checked. They&apos;ll work once it loads, but spelling isn&apos;t checked.
                </p>
            )}
            {roads.some(isUnverified) && (
                <p className="text-xs text-amber-300/80">
                    Roads marked <AlertTriangle className="w-3 h-3 inline -mt-0.5" aria-hidden="true" /> aren&apos;t
                    in this town&apos;s road data. A rule for a road that doesn&apos;t match anything never applies.
                </p>
            )}
        </div>
    );
}
