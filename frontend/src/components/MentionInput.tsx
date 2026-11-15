import { useMemo, useRef, useState } from 'react';
import { Building2, User as UserIcon } from 'lucide-react';

export interface MentionOption {
    kind: 'user' | 'department';
    id: number;
    label: string;
    sub?: string;
}

interface Props {
    value: string;
    onChange: (value: string) => void;
    tags: MentionOption[];
    onTagsChange: (tags: MentionOption[]) => void;
    options: MentionOption[];
    /** Off for public replies: tags are for internal notes only. */
    enabled: boolean;
    onSubmit: () => void;
    placeholder: string;
    ariaLabel: string;
    className: string;
}

const MAX_RESULTS = 6;

/** The "@query" being typed at the caret, or null. */
function activeQuery(text: string, caret: number): { start: number; query: string } | null {
    const at = text.lastIndexOf('@', caret - 1);
    if (at < 0 || (at > 0 && !/\s/.test(text[at - 1]))) return null;
    const query = text.slice(at + 1, caret);
    if (query.length > 40 || /[\n@]/.test(query)) return null;
    return { start: at, query };
}

/** Tags whose "@Label" is still in the text: deleting the words drops the tag. */
export function liveTags(text: string, tags: MentionOption[]): MentionOption[] {
    return tags.filter(t => text.includes(`@${t.label}`));
}

/**
 * A one-line comment box with @ tagging of staff and departments. The text
 * keeps "@Name" as written; the ids travel separately in `tags`.
 */
export default function MentionInput({
    value, onChange, tags, onTagsChange, options, enabled, onSubmit, placeholder, ariaLabel, className,
}: Props) {
    const ref = useRef<HTMLInputElement>(null);
    const [caret, setCaret] = useState(0);
    const [highlight, setHighlight] = useState(0);
    const [dismissed, setDismissed] = useState(false);

    const active = enabled && !dismissed ? activeQuery(value, caret) : null;
    const matches = useMemo(() => {
        if (!active) return [];
        const q = active.query.toLowerCase();
        return options
            .filter(o => o.label.toLowerCase().split(/\s+/).some(w => w.startsWith(q)) || o.label.toLowerCase().startsWith(q))
            .slice(0, MAX_RESULTS);
    }, [active, options]);
    const open = matches.length > 0;

    const pick = (option: MentionOption) => {
        if (!active) return;
        const before = value.slice(0, active.start);
        const after = value.slice(caret);
        const inserted = `@${option.label} `;
        const next = before + inserted + after;
        onChange(next);
        if (!tags.some(t => t.kind === option.kind && t.id === option.id)) {
            onTagsChange([...tags, option]);
        }
        const pos = before.length + inserted.length;
        setCaret(pos);
        requestAnimationFrame(() => {
            ref.current?.focus();
            ref.current?.setSelectionRange(pos, pos);
        });
    };

    return (
        <div className="relative flex-1 min-w-0">
            <input
                ref={ref}
                type="text"
                role="combobox"
                aria-expanded={open}
                aria-controls="mention-options"
                aria-autocomplete="list"
                aria-activedescendant={open ? `mention-option-${highlight}` : undefined}
                placeholder={placeholder}
                aria-label={ariaLabel}
                value={value}
                onChange={(e) => {
                    onChange(e.target.value);
                    setCaret(e.target.selectionStart ?? e.target.value.length);
                    setHighlight(0);
                    setDismissed(false);
                }}
                onSelect={(e) => setCaret(e.currentTarget.selectionStart ?? 0)}
                onKeyDown={(e) => {
                    // Enter that confirms an IME composition is not a send.
                    if (e.nativeEvent.isComposing) return;
                    if (open) {
                        if (e.key === 'ArrowDown') { e.preventDefault(); setHighlight(h => (h + 1) % matches.length); return; }
                        if (e.key === 'ArrowUp') { e.preventDefault(); setHighlight(h => (h - 1 + matches.length) % matches.length); return; }
                        if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick(matches[Math.min(highlight, matches.length - 1)]); return; }
                        if (e.key === 'Escape') { e.preventDefault(); setDismissed(true); return; }
                    }
                    if (e.key === 'Enter' && !e.shiftKey) onSubmit();
                }}
                className={className}
            />
            {open && (
                <ul
                    id="mention-options"
                    role="listbox"
                    className="absolute z-50 bottom-full mb-2 left-0 w-full max-w-xs rounded-xl border border-white/10 bg-slate-900 shadow-2xl shadow-black/50 p-1"
                >
                    {matches.map((o, i) => {
                        const Icon = o.kind === 'department' ? Building2 : UserIcon;
                        return (
                            <li
                                key={`${o.kind}-${o.id}`}
                                id={`mention-option-${i}`}
                                role="option"
                                aria-selected={i === highlight}
                                onMouseDown={(e) => { e.preventDefault(); pick(o); }}
                                onMouseEnter={() => setHighlight(i)}
                                className={`flex items-center gap-2.5 px-2.5 py-2 rounded-lg cursor-pointer text-sm ${i === highlight ? 'bg-white/10 text-white' : 'text-white/80'}`}
                            >
                                <span className={`flex items-center justify-center w-6 h-6 rounded-md ${o.kind === 'department' ? 'bg-primary-500/20 text-primary-200' : 'bg-white/10 text-white/70'}`}>
                                    <Icon className="w-3.5 h-3.5" aria-hidden="true" />
                                </span>
                                <span className="min-w-0">
                                    <span className="block truncate">{o.label}</span>
                                    {o.sub && <span className="block truncate text-[11px] text-white/45">{o.sub}</span>}
                                </span>
                            </li>
                        );
                    })}
                </ul>
            )}
        </div>
    );
}
