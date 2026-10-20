import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown, Download, Signpost, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { api, type RedirectStatistics } from '../services/api';
import { Chip } from './ui';
import {
    boundsOfPoints,
    CONTINENTAL_US_CENTER,
    createMap,
    el,
    hasMapCredential,
    popupRoot,
    preferredBaseMap,
    puckIcon,
    rememberBaseMap,
    type MapProviderConfig,
    type MapRenderer,
    type MarkerLayer,
    type PopupHandle,
} from '../maps';
import type { RedirectPoint } from '../services/api';

/* Residents the town pointed to another agency instead of taking a report.
 *
 * Built from the same pieces as the other Statistics panels: the glass card,
 * the uppercase micro-labels, Chip for every short status-like value. Each chip
 * carries one meaning and keeps it -- warning/success for the change since the
 * previous period, success for "contacted", neutral for a road, info for a
 * whole-category redirect -- so the panel reads the same way everywhere. */

export const PERIODS = [30, 90, 365] as const;
const OPEN_KEY = 'pinpoint311.statistics.redirects-open';
const PERIOD_LABEL: Record<number, string> = { 30: '30 days', 90: '90 days', 365: '1 year' };

/** Fixed order, so an agency keeps its colour between the list and the map. */
export const AGENCY_COLORS = ['#fbbf24', '#38bdf8', '#e879f9', '#2dd4bf', '#a3e635', '#fb7185', '#fb923c', '#a78bfa'];

/** "Traffic Safety Concerns (Non-Emergency)" -> "Traffic Safety Concerns", for a one-line list. */
export const shortCategory = (name: string) => name.replace(/\s*\([^)]*\)\s*/g, ' ').trim() || name;

const pct = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);

function Delta({ now, before, days }: { now: number; before: number; days: number }) {
    const diff = now - before;
    const span = PERIOD_LABEL[days] ?? `${days} days`;
    if (before === 0 && now === 0) return null;
    const title = `${before} in the previous ${span}`;
    if (diff === 0) return <Chip tone="neutral" icon={Minus} title={title}>Same as previous period</Chip>;
    // More residents turned away is the thing to notice, so up is the warning.
    return diff > 0
        ? <Chip tone="warning" icon={TrendingUp} title={title}>+{diff} vs previous period</Chip>
        : <Chip tone="success" icon={TrendingDown} title={title}>{diff} vs previous period</Chip>;
}

function Tile({ label, tone, children, footer }: {
    label: string; tone: 'amber' | 'plain' | 'emerald'; children: React.ReactNode; footer?: React.ReactNode;
}) {
    const box = tone === 'amber'
        ? 'bg-gradient-to-br from-amber-500/20 to-amber-500/5 border-amber-500/30'
        : tone === 'emerald'
            ? 'bg-gradient-to-br from-emerald-500/20 to-emerald-500/5 border-emerald-500/30'
            : 'bg-white/[0.04] border-white/10';
    const labelColor = tone === 'amber' ? 'text-amber-200' : tone === 'emerald' ? 'text-emerald-200' : 'text-white/60';
    return (
        <div className={`border rounded-xl p-3 sm:p-4 ${box}`}>
            <div className={`text-[10px] sm:text-xs font-medium uppercase tracking-wider ${labelColor}`}>{label}</div>
            <div className="text-2xl font-bold text-white mt-1 tabular-nums">{children}</div>
            {footer && <div className="mt-1.5">{footer}</div>}
        </div>
    );
}

function Trend({ weeks }: { weeks: RedirectStatistics['trend'] }) {
    const max = Math.max(1, ...weeks.map(w => w.count));
    const months: { i: number; label: string }[] = [];
    weeks.forEach((w, i) => {
        const d = new Date(`${w.week}T00:00:00`);
        const label = d.toLocaleDateString(undefined, { month: 'short' });
        if (!months.length || months[months.length - 1].label !== label) months.push({ i, label });
    });
    const summary = weeks.map(w => `${w.week}: ${w.count}`).join(', ');
    return (
        <div>
            <div className="flex items-end gap-[3px] h-12" role="img" aria-label={`Redirects per week. ${summary}`}>
                {weeks.map(w => (
                    <div key={w.week} title={`Week of ${w.week}: ${w.count}`}
                        className={`flex-1 rounded-t-sm ${w.count === max && w.count > 0 ? 'bg-amber-300' : 'bg-amber-400/60'}`}
                        style={{ height: `${Math.max(w.count ? 8 : 3, (w.count / max) * 100)}%` }} />
                ))}
            </div>
            <div className="relative h-4 mt-1 text-[10px] text-white/40" aria-hidden="true">
                {months.map(m => (
                    <span key={`${m.label}-${m.i}`} className="absolute" style={{ left: `${(m.i / Math.max(1, weeks.length)) * 100}%` }}>{m.label}</span>
                ))}
            </div>
        </div>
    );
}

function ExportForm({ days, agencies, onClose }: { days: number; agencies: string[]; onClose: () => void }) {
    const [who, setWho] = useState<'all' | 'not_contacted'>('all');
    const [agency, setAgency] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const id = useId();
    return (
        <div role="dialog" aria-label="Export redirects"
            className="absolute right-0 top-full mt-2 z-20 w-72 rounded-xl border border-white/15 bg-[#1e1b4b]/95 backdrop-blur-xl shadow-2xl p-4 space-y-3">
            <fieldset className="space-y-1.5">
                <legend className="text-[11px] uppercase tracking-wider text-white/50 mb-1">Who</legend>
                {([['all', 'Everyone redirected'], ['not_contacted', "Didn't contact the agency"]] as const).map(([v, label]) => (
                    <label key={v} className="flex items-center gap-2 text-sm text-white/85 cursor-pointer">
                        <input type="radio" name={`${id}-who`} checked={who === v} onChange={() => setWho(v)} className="accent-indigo-400" />
                        {label}
                    </label>
                ))}
            </fieldset>
            <div>
                <label htmlFor={`${id}-agency`} className="text-[11px] uppercase tracking-wider text-white/50">Agency</label>
                <select id={`${id}-agency`} value={agency} onChange={e => setAgency(e.target.value)} className="glass-input text-sm py-1.5 mt-1 w-full">
                    <option value="">All agencies</option>
                    {agencies.map(a => <option key={a} value={a}>{a}</option>)}
                </select>
            </div>
            {error && <p role="alert" className="text-xs text-red-200">{error}</p>}
            <div className="flex justify-end gap-2 pt-1">
                <button type="button" onClick={onClose} className="px-3 py-1.5 rounded-lg text-xs text-white/70 hover:text-white">Cancel</button>
                <button type="button" disabled={busy}
                    onClick={async () => {
                        setBusy(true); setError(null);
                        try { await api.downloadRedirects(days, agency || undefined, who === 'not_contacted'); onClose(); }
                        catch (e) { setError((e as Error).message || "The export didn't finish. Try again."); }
                        finally { setBusy(false); }
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-primary-500 hover:bg-primary-400 text-xs font-medium text-white disabled:opacity-50">
                    <Download className="w-3.5 h-3.5" aria-hidden="true" />{busy ? 'Preparing…' : 'Download CSV'}
                </button>
            </div>
        </div>
    );
}

const ENDED: Record<string, string> = {
    left: 'Left the page',
    back: 'Went back to choose again',
    contact: "Used the agency's contact details",
    submit_refused: 'Submit was refused',
};
const CONTACT_BY: Record<string, string> = { phone: 'by phone', email: 'by email', url: 'on their website' };

/** Everything recorded about one redirect, in the staff map's popup style. */
export function redirectPopup(p: RedirectPoint, color: string): HTMLElement {
    const when = p.when ? new Date(p.when).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : null;
    const row = (label: string, value: string | null | undefined) => value ? el('div', {
        style: 'display:flex; justify-content:space-between; gap:12px; padding:5px 0; border-top:1px solid #eef0f4; font-size:12px;',
        children: [
            el('span', { style: 'color:#6b7280;', text: label }),
            el('span', { style: 'color:#111827; font-weight:600; text-align:right;', text: value }),
        ],
    }) : null;
    const contacted = p.contacted
        ? `Yes${p.contact_kind && CONTACT_BY[p.contact_kind] ? `, ${CONTACT_BY[p.contact_kind]}` : ''}`
        : 'No';
    return popupRoot('padding: 14px 16px; min-width: 230px; max-width: 290px;', [
        el('div', {
            style: 'display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:8px;',
            children: [
                el('span', {
                    style: 'display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:600; color:#374151;',
                    children: [
                        el('span', { style: `width:9px; height:9px; border-radius:9999px; background:${color}; display:inline-block;` }),
                        p.agency,
                    ],
                }),
                el('span', {
                    style: `font-size:10px; padding:3px 8px; border-radius:9999px; font-weight:700; text-transform:uppercase; letter-spacing:.03em; ${p.contacted ? 'background:#dcfce7; color:#166534;' : 'background:#fef3c7; color:#92400e;'}`,
                    text: p.contacted ? 'Contacted' : 'Not contacted',
                }),
            ],
        }),
        el('h3', { style: 'margin:0 0 2px 0; font-size:15px; font-weight:700; color:#111827;', text: p.road || p.service || 'Redirect' }),
        el('p', {
            style: 'margin:0 0 8px 0; font-size:12px; color:#6b7280;',
            text: p.kind === 'category' ? 'The whole category is handled by this agency' : "This road belongs to this agency",
        }),
        // The heading is the road (or, for a whole category, the category);
        // it is not repeated as a row.
        p.road ? row('Category', p.service) : null,
        row('When', when),
        row('Contacted the agency', contacted),
        row('How the visit ended', p.ended_by ? (ENDED[p.ended_by] || p.ended_by) : null),
        el('p', { style: 'margin:8px 0 0 0; font-size:11px; color:#9ca3af;', text: 'Not a request: nothing about the resident is kept.' }),
    ]);
}

function RedirectMap({ stats, colorOf, config, center }: {
    stats: RedirectStatistics; colorOf: (agency: string) => string;
    config: MapProviderConfig | null; center?: { lat: number; lng: number };
}) {
    const ref = useRef<HTMLDivElement>(null);
    const rendererRef = useRef<MapRenderer | null>(null);
    const layerRef = useRef<MarkerLayer | null>(null);
    const popupRef = useRef<PopupHandle | null>(null);
    const [ready, setReady] = useState(false);
    const usable = !!config && hasMapCredential(config);

    useEffect(() => {
        if (!usable || !ref.current || !config) return;
        let cancelled = false;
        createMap(ref.current, config, {
            center: center || CONTINENTAL_US_CENTER, zoom: 12,
            // Satellite like the staff map, or whatever was last chosen.
            baseMapType: preferredBaseMap(),
            controls: {
                zoom: { enabled: true }, fullscreen: { enabled: true }, streetView: { enabled: false },
                baseMapSwitcher: { enabled: true, position: 'top-left', types: ['roadmap', 'satellite', 'hybrid'] },
            },
            colorScheme: 'dark',
        }).then(r => {
            if (cancelled) { r.destroy(); return; }
            rendererRef.current = r;
            popupRef.current = r.createPopup();
            r.on('basemaptypechange', ({ type }) => rememberBaseMap(type));
            setReady(true);
        }).catch(() => undefined);
        return () => {
            cancelled = true;
            popupRef.current?.remove(); popupRef.current = null;
            layerRef.current?.remove(); rendererRef.current?.destroy(); rendererRef.current = null;
        };
    }, [usable, config, center]);

    useEffect(() => {
        const r = rendererRef.current;
        if (!r || !ready) return;
        layerRef.current?.remove();
        const layer = r.createMarkerLayer();
        layer.setMarkers(stats.points.map(p => {
            const color = colorOf(p.agency);
            return {
                position: { lat: p.lat, lng: p.lng },
                // Ringed in white when the resident contacted the agency, the
                // same convention as the legend above the map.
                icon: puckIcon({ fill: color, stroke: p.contacted ? '#ffffff' : color, size: 14, strokeWidth: p.contacted ? 3 : 1 }),
                title: `${p.road || p.service || 'Redirect'} · ${p.agency}${p.contacted ? ' · contacted' : ''}`,
                onClick: (_e: unknown, marker: Parameters<PopupHandle['openAt']>[0]) => {
                    const popup = popupRef.current;
                    if (!popup) return;
                    popup.setContent(redirectPopup(p, color));
                    popup.openAt(marker);
                },
            };
        }));
        layerRef.current = layer;
        const b = boundsOfPoints(stats.points.map(p => ({ lat: p.lat, lng: p.lng })));
        if (b) r.fitBounds(b, { padding: 40 });
    }, [ready, stats, colorOf]);

    if (!usable) {
        return (
            <div className="h-full min-h-[220px] flex items-center justify-center text-center text-xs text-white/40 p-6">
                Set up a map provider to see where residents were redirected.
            </div>
        );
    }
    if (stats.points.length === 0) {
        return <div className="h-full min-h-[220px] flex items-center justify-center text-xs text-white/40">No locations in this period.</div>;
    }
    return <div ref={ref} className="h-full min-h-[260px]" role="region" aria-label="Map of where residents were redirected" />;
}

export default function RedirectStatsPanel({ mapConfig, defaultCenter }: {
    mapConfig: MapProviderConfig | null;
    defaultCenter?: { lat: number; lng: number };
}) {
    const [days, setDays] = useState<number>(90);
    const [stats, setStats] = useState<RedirectStatistics | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [exporting, setExporting] = useState(false);
    // Remembered per browser: a convenience, so an unreadable or blocked
    // storage simply means "open".
    const [open, setOpen] = useState<boolean>(() => {
        try { return localStorage.getItem(OPEN_KEY) !== '0'; } catch { return true; }
    });
    const toggle = () => setOpen(o => {
        try { localStorage.setItem(OPEN_KEY, o ? '0' : '1'); } catch { /* not remembered */ }
        if (o) setExporting(false);
        return !o;
    });
    const bodyId = useId();

    useEffect(() => {
        let live = true;
        setError(null);
        api.getRedirectedStatistics(days)
            .then(s => { if (live) setStats(s); })
            .catch(e => { if (live) setError((e as Error).message); });
        return () => { live = false; };
    }, [days]);

    const colorOf = useMemo(() => {
        const order = (stats?.by_agency || []).map(a => a.label);
        return (agency: string) => AGENCY_COLORS[Math.max(0, order.indexOf(agency)) % AGENCY_COLORS.length];
    }, [stats]);

    const total = stats?.total ?? 0;

    return (
        <section aria-labelledby="redirects-heading" className="bg-white/5 backdrop-blur-sm border border-white/10 rounded-xl p-4 sm:p-6 space-y-4">
            <header className="flex items-start justify-between gap-3 flex-wrap">
                <button type="button" onClick={toggle} aria-expanded={open} aria-controls={open ? bodyId : undefined}
                    className="group flex items-center gap-3 min-w-0 flex-1 text-left rounded-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400/60">
                    <div className="w-9 h-9 rounded-xl bg-amber-500/15 border border-amber-500/25 flex items-center justify-center shrink-0">
                        <Signpost className="w-4 h-4 text-amber-300" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                        <h3 id="redirects-heading" className="text-lg font-semibold text-white flex items-center gap-2">
                            Redirected to Other Agencies
                            <ChevronDown className={`w-4 h-4 text-white/50 group-hover:text-white transition-transform motion-reduce:transition-none ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                        </h3>
                        {open || !stats ? (
                            <p className="text-xs text-white/40">Not filed here · last {PERIOD_LABEL[days]}</p>
                        ) : (
                            // Collapsed: the three facts worth a glance, still readable.
                            <div className="flex flex-wrap items-center gap-1.5 mt-1">
                                <Chip tone="neutral">{total} redirected · {PERIOD_LABEL[days]}</Chip>
                                <Delta now={total} before={stats.previous_total} days={days} />
                                {total > 0 && <Chip tone="success">{pct(stats.contacted, total)}% contacted</Chip>}
                            </div>
                        )}
                    </div>
                </button>
                {open && (
                <div className="flex items-center gap-2 relative">
                    <div role="group" aria-label="Period" className="inline-flex rounded-lg border border-white/15 bg-white/5 p-0.5">
                        {PERIODS.map(p => (
                            <button key={p} type="button" onClick={() => setDays(p)} aria-pressed={days === p}
                                className={`px-2.5 py-1 rounded-md text-xs transition-colors ${days === p ? 'bg-white/15 text-white font-medium' : 'text-white/55 hover:text-white'}`}>
                                {PERIOD_LABEL[p]}
                            </button>
                        ))}
                    </div>
                    <button type="button" onClick={() => setExporting(v => !v)} aria-expanded={exporting} disabled={!total}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-white/15 bg-white/5 hover:bg-white/10 text-xs text-white/85 disabled:opacity-40">
                        <Download className="w-3.5 h-3.5" aria-hidden="true" />Export
                    </button>
                    {exporting && stats && (
                        <ExportForm days={days} agencies={stats.by_agency.map(a => a.label)} onClose={() => setExporting(false)} />
                    )}
                </div>
                )}
            </header>

            {/* Rendered only while open: a map created inside a hidden box
                measures it as zero and draws nothing when shown again. */}
            {open && (
            <div id={bodyId} className="space-y-4">

            {error && <p role="alert" className="text-sm text-red-200">{error}</p>}

            {stats && total === 0 && (
                <p className="text-sm text-white/50">Nobody was redirected in the last {PERIOD_LABEL[days]}.</p>
            )}

            {stats && total > 0 && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                        <Tile label="Redirected" tone="amber" footer={<Delta now={total} before={stats.previous_total} days={days} />}>
                            {total}
                        </Tile>
                        <Tile label="Other agency's road" tone="plain" footer={<Chip tone="neutral">{stats.by_road.length} {stats.by_road.length === 1 ? 'road' : 'roads'}</Chip>}>
                            {stats.road_based}
                        </Tile>
                        <Tile label="Handled elsewhere" tone="plain" footer={<Chip tone="info">Whole category</Chip>}>
                            {stats.category}
                        </Tile>
                        <Tile label="Contacted the agency" tone="emerald" footer={<span className="text-[11px] text-white/55">{stats.contacted} of {total}</span>}>
                            {pct(stats.contacted, total)}%
                        </Tile>
                    </div>

                    <div className="rounded-xl bg-white/[0.03] border border-white/10 p-3 sm:p-4">
                        <div className="flex items-baseline justify-between mb-2">
                            <span className="text-[10px] sm:text-xs font-medium uppercase tracking-wider text-white/60">Per week</span>
                        </div>
                        <Trend weeks={stats.trend} />
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-5 gap-3">
                        <ul className="lg:col-span-2 rounded-xl bg-white/[0.03] border border-white/10 divide-y divide-white/[0.07]">
                            {stats.by_agency.map(a => {
                                const share = pct(a.count, total);
                                const whole = a.roads.length === 0;
                                return (
                                    <li key={a.label} className="px-4 py-3">
                                        <div className="flex items-center gap-2.5">
                                            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: colorOf(a.label) }} aria-hidden="true" />
                                            <span className="text-sm font-medium text-white flex-1 min-w-0 truncate">{a.label}</span>
                                            <span className="text-sm font-semibold text-white tabular-nums">{a.count}</span>
                                        </div>
                                        <div className="ml-5 mt-1.5 h-1 rounded-full bg-white/10" aria-hidden="true">
                                            <div className="h-1 rounded-full" style={{ width: `${share}%`, background: colorOf(a.label) }} />
                                        </div>
                                        <div className="ml-5 mt-2 flex flex-wrap gap-1.5">
                                            {whole && <Chip tone="info">Whole category</Chip>}
                                            {a.roads.slice(0, 4).map(r => (
                                                <Chip key={r.label} tone="neutral">{r.label} · {r.count}</Chip>
                                            ))}
                                            {a.roads.length > 4 && <Chip tone="neutral">+{a.roads.length - 4} more</Chip>}
                                            <Chip tone="success">{pct(a.contacted, a.count)}% contacted</Chip>
                                        </div>
                                        {a.services.length > 0 && (
                                            <p className="ml-5 mt-1.5 text-[11px] text-white/45 truncate"
                                                title={a.services.map(s => `${s.label}: ${s.count}`).join('\n')}>
                                                {a.services.slice(0, 3).map(s => `${shortCategory(s.label)} ${s.count}`).join(' · ')}
                                            </p>
                                        )}
                                    </li>
                                );
                            })}
                        </ul>
                        <div className="lg:col-span-3 rounded-xl bg-white/[0.03] border border-white/10 overflow-hidden flex flex-col">
                            <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-white/10 flex-wrap">
                                <span className="text-[10px] sm:text-xs font-medium uppercase tracking-wider text-white/60">Where</span>
                                <span className="flex items-center gap-1.5 text-[11px] text-white/50">
                                    <span className="w-2.5 h-2.5 rounded-full border-2 border-white bg-white/30" aria-hidden="true" />Ringed: contacted
                                </span>
                            </div>
                            <div className="flex-1">
                                <RedirectMap stats={stats} colorOf={colorOf} config={mapConfig} center={defaultCenter} />
                            </div>
                        </div>
                    </div>
                </>
            )}
            </div>
            )}
        </section>
    );
}
