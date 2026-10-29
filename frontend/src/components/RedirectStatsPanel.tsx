import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown, Download, Signpost, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { api, type RedirectStatistics } from '../services/api';
import { Chip } from './ui';
import {
    boundsOfGeoJson,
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
    type GeoJsonLayerHandle,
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

function Tile({ label, tone, children, footer, aside }: {
    label: string; tone: 'amber' | 'plain' | 'emerald'; children: React.ReactNode; footer?: React.ReactNode;
    aside?: React.ReactNode;
}) {
    const box = tone === 'amber'
        ? 'bg-gradient-to-br from-amber-500/20 to-amber-500/5 border-amber-500/30'
        : tone === 'emerald'
            ? 'bg-gradient-to-br from-emerald-500/20 to-emerald-500/5 border-emerald-500/30'
            : 'bg-white/[0.04] border-white/10';
    const labelColor = tone === 'amber' ? 'text-amber-200' : tone === 'emerald' ? 'text-emerald-200' : 'text-white/60';
    return (
        <div className={`border rounded-xl p-3 sm:p-4 ${box}`}>
            {/* Side by side from sm up; on a phone the tile is ~165px wide and
                a 112px trend line sat on top of the number, so it goes under. */}
            <div className="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:justify-between sm:gap-2">
                <div className="min-w-0">
                    <div className={`text-[10px] sm:text-xs font-medium uppercase tracking-wider ${labelColor}`}>{label}</div>
                    <div className="text-2xl font-bold text-white mt-1 tabular-nums">{children}</div>
                </div>
                {aside}
            </div>
            {footer && <div className="mt-1.5">{footer}</div>}
        </div>
    );
}

const shortDate = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

/** The redirects over the period as a small line inside the Redirected card,
 *  labelled with the period's own first and last day. */
function Sparkline({ stats }: { stats: RedirectStatistics }) {
    const weeks = stats.trend;
    if (weeks.length < 2) return null;
    const max = Math.max(1, ...weeks.map(w => w.count));
    const W = 120, H = 34;
    const pts = weeks.map((w, i) => [(i / (weeks.length - 1)) * W, H - 3 - (w.count / max) * (H - 8)] as const);
    const summary = weeks.map(w => `week of ${shortDate(w.week)}: ${w.count}`).join(', ');
    return (
        <div className="w-full sm:w-28 shrink-0">
            <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-9" role="img" aria-label={`Redirects each week, ${summary}`}>
                <polyline fill="none" stroke="#fcd34d" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round"
                    points={pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')} />
                <circle cx={pts[pts.length - 1][0]} cy={pts[pts.length - 1][1]} r="2.5" fill="#fcd34d" />
            </svg>
            <div className="flex justify-between text-[10px] text-white/40 mt-0.5" aria-hidden="true">
                <span>{shortDate(stats.start)}</span><span>{shortDate(stats.end)}</span>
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
    left: 'left the page',
    back: 'went back to choose again',
    contact: "used the agency's contact details",
    submit_refused: 'submit was refused',
};
const CONTACT_BY: Record<string, string> = { phone: 'by phone', email: 'by email', url: 'on their website' };
// The staff map's own status pill colours (StaffDashboardMap STATUS_COLORS).
const PILL = { contacted: '#22c55e', not: '#f59e0b' };

/**
 * One redirect, in exactly the staff map's popup structure: the indigo
 * monospace line (there the request id, here when it happened) with a solid
 * status pill, the category as the title, a one-sentence description, and the
 * pin line. No "view details" button: a redirect never became a request.
 */
export function redirectPopup(p: RedirectPoint): HTMLElement {
    const at = p.when ? new Date(p.when) : null;
    // Short, like a request id fits the slot: the year only when it is not this one.
    const when = at ? at.toLocaleString(undefined, {
        month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',
        ...(at.getFullYear() !== new Date().getFullYear() ? { year: 'numeric' as const } : {}),
    }) : 'Redirect';
    const why = p.kind === 'category'
        ? `Sent to ${p.agency}, which handles all of these reports.`
        : `Sent to ${p.agency}, which looks after this road.`;
    const did = p.contacted
        ? `Contacted them${p.contact_kind && CONTACT_BY[p.contact_kind] ? ` ${CONTACT_BY[p.contact_kind]}` : ''}.`
        : `Didn't contact them${p.ended_by && ENDED[p.ended_by] ? `; ${ENDED[p.ended_by]}` : ''}.`;
    return popupRoot('padding: 16px; max-width: 300px;', [
        el('div', {
            style: 'display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; gap: 8px;',
            children: [
                el('span', {
                    style: 'font-size: 12px; color: #6366f1; font-family: monospace; font-weight: 600;',
                    text: when,
                }),
                el('span', {
                    style: `font-size: 11px; padding: 4px 10px; border-radius: 9999px; background: ${p.contacted ? PILL.contacted : PILL.not}; color: white; font-weight: 600; text-transform: uppercase; white-space: nowrap;`,
                    text: p.contacted ? 'Contacted' : 'Not contacted',
                }),
            ],
        }),
        el('h3', {
            style: 'margin: 0 0 8px 0; font-size: 16px; font-weight: 700; color: #1f2937;',
            text: p.service || 'Redirect',
        }),
        el('p', {
            style: `margin: 0 0 ${p.road ? '12px' : '0'} 0; font-size: 13px; color: #4b5563; line-height: 1.5;`,
            text: `${why} ${did}`,
        }),
        p.road ? el('p', {
            style: 'margin: 0; font-size: 12px; color: #6b7280;',
            text: `\u{1F4CD} ${p.road}`,
        }) : null,
    ]);
}

type BlockedRoads = Awaited<ReturnType<typeof api.getBlockedRoads>>;

/** A blocked road, clicked: the same popup structure as a pin. */
function roadPopup(road: string, agency: string, categories: string[]): HTMLElement {
    return popupRoot('padding: 16px; max-width: 300px;', [
        el('div', {
            style: 'display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; gap: 8px;',
            children: [
                el('span', { style: 'font-size: 12px; color: #6366f1; font-family: monospace; font-weight: 600;', text: 'Blocked road' }),
                el('span', {
                    style: 'font-size: 11px; padding: 4px 10px; border-radius: 9999px; background: #6366f1; color: white; font-weight: 600; text-transform: uppercase; white-space: nowrap;',
                    text: 'Redirected',
                }),
            ],
        }),
        el('h3', { style: 'margin: 0 0 8px 0; font-size: 16px; font-weight: 700; color: #1f2937;', text: road }),
        el('p', {
            style: 'margin: 0; font-size: 13px; color: #4b5563; line-height: 1.5;',
            text: `Looked after by ${agency}. Reports here for ${categories.join(', ') || 'these categories'} are sent to them.`,
        }),
    ]);
}

function RedirectMap({ stats, colorOf, config, center, boundary, roads }: {
    stats: RedirectStatistics; colorOf: (agency: string) => string;
    config: MapProviderConfig | null; center?: { lat: number; lng: number };
    boundary?: object | null; roads: BlockedRoads | null;
}) {
    const ref = useRef<HTMLDivElement>(null);
    const rendererRef = useRef<MapRenderer | null>(null);
    const layerRef = useRef<MarkerLayer | null>(null);
    const popupRef = useRef<PopupHandle | null>(null);
    const overlayRefs = useRef<GeoJsonLayerHandle[]>([]);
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
            overlayRefs.current.forEach(l => l.remove()); overlayRefs.current = [];
            popupRef.current?.remove(); popupRef.current = null;
            layerRef.current?.remove(); rendererRef.current?.destroy(); rendererRef.current = null;
        };
    }, [usable, config, center]);

    // Under the pins: the town outline (the staff map's style) and the roads
    // other agencies look after, thin and faint in each agency's colour.
    useEffect(() => {
        const r = rendererRef.current;
        if (!r || !ready) return;
        overlayRefs.current.forEach(l => l.remove());
        overlayRefs.current = [];
        if (boundary) {
            overlayRefs.current.push(r.addGeoJsonLayer({
                data: boundary,
                style: { fillColor: '#6366f1', fillOpacity: 0.06, strokeColor: '#818cf8', strokeWidth: 2, strokeOpacity: 0.85 },
            }));
        }
        if (roads?.features.length) {
            overlayRefs.current.push(r.addGeoJsonLayer({
                data: roads,
                style: (f) => ({
                    strokeColor: colorOf(String((f.properties as { agency?: string })?.agency || '')),
                    strokeWidth: 3, strokeOpacity: 0.55,
                }),
                onFeatureClick: (f, e) => {
                    const p = (f.properties || {}) as { agency?: string; road?: string; categories?: string[] };
                    const popup = popupRef.current;
                    if (!popup) return;
                    popup.setContent(roadPopup(p.road || 'Road', p.agency || 'Another agency', p.categories || []));
                    popup.openAt(e.position);
                },
            }));
        }
    }, [ready, boundary, roads, colorOf]);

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
                    popup.setContent(redirectPopup(p));
                    popup.openAt(marker);
                },
            };
        }));
        layerRef.current = layer;
        // The town when there is an outline, so the view is the same place
        // every time; otherwise wherever the pins are.
        const b = (boundary && boundsOfGeoJson(boundary)) || boundsOfPoints(stats.points.map(p => ({ lat: p.lat, lng: p.lng })));
        if (b) r.fitBounds(b, { padding: 30 });
    }, [ready, stats, colorOf, boundary]);

    if (!usable) {
        return (
            <div className="h-full min-h-[220px] flex items-center justify-center text-center text-xs text-white/40 p-6">
                Set up a map provider to see where residents were redirected.
            </div>
        );
    }
    if (stats.points.length === 0 && !boundary && !roads?.features.length) {
        return <div className="h-full min-h-[220px] flex items-center justify-center text-xs text-white/40">No locations in this period.</div>;
    }
    return <div ref={ref} className="h-full min-h-[260px]" role="region" aria-label="Map of where residents were redirected" />;
}

export default function RedirectStatsPanel({ mapConfig, defaultCenter, boundary }: {
    mapConfig: MapProviderConfig | null;
    defaultCenter?: { lat: number; lng: number };
    /** The town outline, drawn under the pins like on the staff map. */
    boundary?: object | null;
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
    const [roads, setRoads] = useState<BlockedRoads | null>(null);
    useEffect(() => {
        if (!open) return;
        let live = true;
        api.getBlockedRoads().then(r => { if (live) setRoads(r); }).catch(() => undefined);
        return () => { live = false; };
    }, [open]);

    useEffect(() => {
        let live = true;
        setError(null);
        api.getRedirectedStatistics(days)
            .then(s => { if (live) setStats(s); })
            .catch(e => { if (live) setError((e as Error).message); });
        return () => { live = false; };
    }, [days]);

    const colorOf = useMemo(() => {
        // Agencies with redirects first, in the list's order; then any whose
        // roads are drawn but nobody has been sent to yet.
        const order = (stats?.by_agency || []).map(a => a.label);
        for (const f of roads?.features || []) {
            if (!order.includes(f.properties.agency)) order.push(f.properties.agency);
        }
        return (agency: string) => AGENCY_COLORS[Math.max(0, order.indexOf(agency)) % AGENCY_COLORS.length];
    }, [stats, roads]);

    const total = stats?.total ?? 0;

    return (
        <section aria-labelledby="redirects-heading" className="bg-white/5 backdrop-blur-sm border border-white/10 rounded-xl p-4 sm:p-6 space-y-4">
            <header className="flex items-start justify-between gap-3 flex-wrap">
                {/* flex: 1 1 16rem, so on a phone the title takes the row and the
                    period and Export controls wrap underneath. With flex-1 (a
                    zero basis) the title shrank to one word per line instead. */}
                <button type="button" onClick={toggle} aria-expanded={open} aria-controls={open ? bodyId : undefined}
                    className="group flex items-center gap-3 min-w-0 flex-[1_1_16rem] text-left rounded-xl focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-400/60">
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
                <div className="flex flex-wrap items-center gap-2 relative">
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
                        <Tile label="Redirected" tone="amber" aside={<Sparkline stats={stats} />}
                            footer={<Delta now={total} before={stats.previous_total} days={days} />}>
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
                                <RedirectMap stats={stats} colorOf={colorOf} config={mapConfig} center={defaultCenter}
                                    boundary={boundary} roads={roads} />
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
