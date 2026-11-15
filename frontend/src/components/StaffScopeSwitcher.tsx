import { useState } from 'react';
import { ChevronDown, Landmark, User, Users } from 'lucide-react';

export type StaffScope = 'me' | 'department' | 'all';

export interface ScopeDepartment {
    id: number;
    name: string;
    count: number;
}

interface Props {
    scope: StaffScope;
    /** With scope "department": one of the user's departments, or null for all of them. */
    departmentId: number | null;
    onChange: (scope: StaffScope, departmentId: number | null) => void;
    counts: { me: number; myDepartments: number; all: number };
    /** The user's own departments. Listed under My Departments when there are two or more. */
    departments: ScopeDepartment[];
    /** All Departments is for admins: staff see only their departments' requests. */
    showAll: boolean;
}

/**
 * Whose requests the list shows: Assigned to Me, My Departments (and each of
 * them, for someone in more than one), and, for admins, All Departments.
 *
 * A list, not a row of buttons, because a person can belong to several
 * departments. On a phone it folds to the selected row; the chevron opens the
 * rest.
 */
export default function StaffScopeSwitcher({ scope, departmentId, onChange, counts, departments, showAll }: Props) {
    const [open, setOpen] = useState(false);
    const listDepartments = departments.length > 1;

    type Row = { key: string; scope: StaffScope; dept: number | null; label: string; count: number; icon?: typeof User; sub?: boolean };
    const rows: Row[] = [
        { key: 'me', scope: 'me', dept: null, label: 'Assigned to Me', count: counts.me, icon: User },
        { key: 'dept', scope: 'department', dept: null, label: 'My Departments', count: counts.myDepartments, icon: Users },
        ...(listDepartments ? departments.map(d => ({
            key: `dept-${d.id}`, scope: 'department' as const, dept: d.id, label: d.name, count: d.count, sub: true,
        })) : []),
        ...(showAll ? [{ key: 'all', scope: 'all' as const, dept: null, label: 'All Departments', count: counts.all, icon: Landmark }] : []),
    ];
    const isSelected = (r: Row) => r.scope === scope && (r.scope !== 'department' || r.dept === (listDepartments ? departmentId : null));
    const groupStart = (r: Row, i: number) => i > 0 && !r.sub;

    return (
        <div
            role="group"
            aria-label="Filter by assignment"
            className="rounded-2xl border border-white/10 bg-black/20 shadow-[inset_0_1px_3px_rgba(0,0,0,0.25)] p-1.5"
        >
            {rows.map((r, i) => {
                const selected = isSelected(r);
                const Icon = r.icon;
                // On a phone only the selected row shows until the list is opened.
                const foldable = !selected && !open;
                return (
                    <div key={r.key} className={foldable ? 'hidden sm:block' : ''}>
                        {groupStart(r, i) && (
                            <div aria-hidden="true" className={`h-px bg-white/[0.06] mx-2 my-1 ${!open ? 'hidden sm:block' : ''}`} />
                        )}
                        <div className={`relative rounded-xl transition-colors ${selected
                            ? 'bg-gradient-to-r from-primary-500/30 to-violet-600/10 ring-1 ring-inset ring-primary-400/40'
                            : 'hover:bg-white/[0.05]'}`}>
                            <button
                                type="button"
                                aria-pressed={selected}
                                onClick={() => { onChange(r.scope, r.dept); setOpen(false); }}
                                className={`w-full min-w-0 flex items-center gap-3 rounded-xl text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-300 ${r.sub ? 'px-3 py-1.5' : 'px-3 py-2.5'} ${selected ? 'pr-12 sm:pr-3' : ''}`}
                            >
                                <span className={`w-5 shrink-0 inline-flex justify-center ${selected ? 'text-primary-200' : 'text-white/60'}`}>
                                    {Icon && <Icon className="w-[18px] h-[18px]" aria-hidden="true" />}
                                </span>
                                <span className={`flex-1 min-w-0 truncate ${r.sub ? 'text-[13.5px]' : 'text-[14.5px]'} ${selected ? 'font-semibold text-white' : r.sub ? 'font-medium text-white/70' : 'font-medium text-white/85'}`}>
                                    {r.label}
                                </span>
                                <span className={`min-w-[28px] h-[22px] px-2 rounded-full inline-flex items-center justify-center text-xs font-semibold tabular-nums border ${selected
                                    ? 'bg-primary-500/35 text-indigo-100 border-primary-400/50'
                                    : 'bg-white/[0.06] text-white/75 border-white/10'}`}>
                                    {r.count}
                                </span>
                            </button>
                            {selected && (
                                <button
                                    type="button"
                                    onClick={() => setOpen(o => !o)}
                                    aria-expanded={open}
                                    aria-label={open ? 'Hide other views' : 'Show other views'}
                                    className="sm:hidden absolute right-1.5 top-1/2 -translate-y-1/2 p-2 rounded-lg text-white/70 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-300"
                                >
                                    <ChevronDown className={`w-4 h-4 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                                </button>
                            )}
                        </div>
                    </div>
                );
            })}
        </div>
    );
}
