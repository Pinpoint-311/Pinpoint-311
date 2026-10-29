import { useEffect, useId, useRef, useState } from 'react';

import { api } from '../services/api';

/**
 * One road, picked from the town's road data -- for a limit's cross street.
 *
 * The search takes the words in any order ("village new" finds New Village
 * Rd, "571" finds CR 571). Free text is still accepted, as in RoadListInput:
 * the road table may not be loaded yet.
 */

interface RoadComboboxProps {
    label: string;
    value: string;
    onChange: (value: string) => void;
    placeholder?: string;
    /** A road to leave out of the suggestions: the road being limited. */
    exclude?: string;
}

export default function RoadCombobox({ label, value, onChange, placeholder, exclude }: RoadComboboxProps) {
    const id = useId();
    const listboxId = `${id}-options`;
    const [query, setQuery] = useState(value);
    const [options, setOptions] = useState<string[]>([]);
    const [open, setOpen] = useState(false);
    const [active, setActive] = useState(-1);
    const seq = useRef(0);

    useEffect(() => { setQuery(value); }, [value]);

    useEffect(() => {
        const q = query.trim();
        if (!q || q === value) { setOptions([]); return; }
        const mine = ++seq.current;
        const timer = setTimeout(() => {
            api.searchRoads(q)
                .then(result => {
                    if (mine !== seq.current) return;
                    const skip = (exclude || '').toLowerCase();
                    const names = result.roads.map(r => r.name).filter(n => n.toLowerCase() !== skip);
                    setOptions(Array.from(new Set(names)));
                    setActive(names.length ? 0 : -1);
                })
                .catch(() => mine === seq.current && setOptions([]));
        }, 180);
        return () => clearTimeout(timer);
    }, [query, value, exclude]);

    const pick = (name: string) => {
        onChange(name.trim());
        setQuery(name.trim());
        setOptions([]);
        setOpen(false);
    };

    const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
        if (event.key === 'ArrowDown') {
            event.preventDefault();
            setOpen(true);
            setActive(i => Math.min(i + 1, options.length - 1));
        } else if (event.key === 'ArrowUp') {
            event.preventDefault();
            setActive(i => Math.max(i - 1, 0));
        } else if (event.key === 'Enter') {
            event.preventDefault();
            pick(active >= 0 && options[active] ? options[active] : query);
        } else if (event.key === 'Escape') {
            setOpen(false);
        }
    };

    const showList = open && options.length > 0;
    return (
        <div className="relative min-w-0 flex-1">
            <label htmlFor={id} className="block text-xs text-white/60 mb-1">{label}</label>
            <input
                id={id}
                type="text"
                role="combobox"
                aria-expanded={showList}
                aria-controls={listboxId}
                aria-autocomplete="list"
                aria-activedescendant={showList && active >= 0 ? `${listboxId}-${active}` : undefined}
                value={query}
                placeholder={placeholder}
                onChange={e => { setQuery(e.target.value); setOpen(true); }}
                onFocus={() => setOpen(true)}
                onBlur={() => { if (query.trim() !== value) onChange(query.trim()); setOpen(false); }}
                onKeyDown={onKeyDown}
                className="w-full rounded-lg bg-white/[0.06] border border-white/15 text-sm text-white placeholder-white/30 px-2.5 py-1.5 focus:outline-none focus:border-primary-400 focus:ring-2 focus:ring-primary-400"
            />
            {showList && (
                <ul
                    id={listboxId}
                    role="listbox"
                    aria-label={`Roads for ${label}`}
                    className="absolute z-40 left-0 right-0 mt-1 max-h-52 overflow-auto rounded-xl border border-white/15 bg-slate-900/95 backdrop-blur-xl shadow-2xl shadow-black/40 py-1"
                >
                    {options.map((name, index) => (
                        <li
                            key={name}
                            id={`${listboxId}-${index}`}
                            role="option"
                            aria-selected={index === active}
                            onMouseEnter={() => setActive(index)}
                            onMouseDown={e => { e.preventDefault(); pick(name); }}
                            className={`cursor-pointer px-3 py-1.5 text-sm text-white ${index === active ? 'bg-white/10' : 'hover:bg-white/[0.06]'}`}
                        >
                            {name}
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
