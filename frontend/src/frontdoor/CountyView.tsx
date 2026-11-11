import { useCallback, useEffect, useMemo, useState } from 'react';
import type React from 'react';
import { ChevronDown, ExternalLink, Map as MapIcon } from 'lucide-react';
import { Button, Card, Checkbox, Chip, Input, Select } from '../components/ui';
import type { ChipTone } from '../components/ui';
import StaffDashboardMap from '../components/StaffDashboardMap';
import { mapProviderReady, resolveMapProviderConfig } from '../maps';
import { useAnnounce } from '../context/AccessibilityContext';
import type { ServiceDefinition, ServiceRequest } from '../types';
import { hubApi, type Overview } from './hubApi';
import { Swatch, errorText, type PageProps } from './shared';

const PAGE = 25;
const STATUSES = ['open', 'in_progress', 'closed'] as const;
const STATUS_TONE: Record<string, ChipTone> = { open: 'danger', in_progress: 'warning', closed: 'success' };
const STATE_TONE: Record<string, ChipTone> = { ok: 'success', not_shared: 'neutral', unavailable: 'warning', misconfigured: 'danger' };

type Filters = { towns: string[]; category: string; status: string; from: string; to: string };

function readUrl(): Filters {
    const p = new URLSearchParams(window.location.search);
    return {
        towns: (p.get('towns') || '').split(',').filter(Boolean),
        category: p.get('category') || '', status: p.get('status') || '', from: p.get('from') || '', to: p.get('to') || '',
    };
}

function writeUrl(f: Filters) {
    const p = new URLSearchParams();
    if (f.towns.length) p.set('towns', f.towns.join(','));
    for (const k of ['category', 'status', 'from', 'to'] as const) if (f[k]) p.set(k, f[k]);
    const qs = p.toString();
    history.replaceState(null, '', qs ? `/county?${qs}` : '/county');
}

/** Requests across the towns that share them: map, counts, list, filters. */
export default function CountyView({ config, t, lang, maps }: PageProps) {
    const announce = useAnnounce();
    const [draft, setDraft] = useState<Filters>(readUrl);
    const [data, setData] = useState<Overview | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const [shown, setShown] = useState(PAGE);

    const load = useCallback(async (f: Filters) => {
        setLoading(true);
        setError(null);
        try {
            const d = await hubApi<Overview>('/api/overview', {
                params: { towns: f.towns.join(','), category: f.category, status: f.status, from: f.from, to: f.to },
            });
            setData(d);
            announce(t('requests_count', { n: d.counts.total }));
        } catch (err) {
            setData(null);
            setError(errorText(err, t));
        } finally {
            setLoading(false);
            setShown(PAGE);
        }
    }, [announce, t]);

    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(() => { void load(draft); }, []);

    const apply = (e: React.FormEvent) => { e.preventDefault(); writeUrl(draft); void load(draft); };
    const resetFilters = () => {
        const empty = { towns: [], category: '', status: '', from: '', to: '' };
        setDraft(empty);
        writeUrl(empty);
        void load(empty);
    };

    const memberOf = (id: string) => config.members.find((m) => m.id === id);
    const fmtDate = (iso: string | null) => {
        if (!iso) return '';
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return '';
        try { return new Intl.DateTimeFormat(lang, { year: 'numeric', month: 'short', day: 'numeric' }).format(d); } catch { return iso.slice(0, 10); }
    };
    const statusLabel = (s: string) => t(`status_${s}`);

    // The portal's community map, fed from the overview: one pin per request,
    // the category doubling as the map's own category filter.
    const urls = useMemo(() => new Map((data?.requests || []).map((r) => [r.id, r.url])), [data]);
    const mapRequests = useMemo(() => (data?.requests || [])
        .filter((r) => r.lat !== null && r.long !== null)
        .map((r, i) => ({
            id: i + 1, service_request_id: r.id, service_code: r.service_name,
            service_name: `${r.service_name} · ${memberOf(r.member)?.display_name || r.member}`,
            description: r.address || '', address: r.address, status: r.status,
            lat: r.lat, long: r.long, requested_datetime: r.requested,
        }) as unknown as ServiceRequest), [data]); // eslint-disable-line react-hooks/exhaustive-deps
    const mapServices = useMemo(() => (data?.categories || [])
        .map((name, i) => ({ id: i + 1, service_code: name, service_name: name }) as unknown as ServiceDefinition), [data]);
    const mapConfig = useMemo(() => resolveMapProviderConfig(maps), [maps]);
    const [wide] = useState(() => typeof window.matchMedia === 'function' && window.matchMedia('(min-width: 640px)').matches);
    const active = draft.towns.length + (['category', 'status', 'from', 'to'] as const).filter((k) => draft[k]).length;

    return (
        <div className="space-y-8">
            <div className="text-center space-y-4 pt-4 sm:pt-6">
                <h1 className="text-4xl md:text-5xl font-bold text-gradient">{t('county_title')}</h1>
                <p className="text-lg text-white/60 max-w-2xl mx-auto">{t('county_intro')}</p>
            </div>

            <Card>
                {/* Folded on a phone: open, the town list alone filled the first
                    screen and the requests started two screens down. */}
                <details open={wide || undefined} className="group">
                <summary className="cursor-pointer list-none flex items-center justify-between gap-3 rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70">
                    <h2 className="text-lg font-semibold text-white">
                        {t('filters')} {active > 0 && <span className="text-white/50 font-normal">{t('filters_active', { n: active })}</span>}
                    </h2>
                    <ChevronDown className="w-5 h-5 text-white/60 transition-transform group-open:rotate-180" aria-hidden="true" />
                </summary>
                <form onSubmit={apply} noValidate className="space-y-5 mt-5">
                    <fieldset>
                        <legend className="block text-sm font-medium text-white/70 mb-2">{t('filter_towns')}</legend>
                        <div className="flex flex-wrap gap-x-5 gap-y-3">
                            {config.members.map((m) => (
                                <label key={m.id} className="flex items-center gap-2 text-white/80 cursor-pointer">
                                    <Checkbox
                                        checked={draft.towns.includes(m.id)}
                                        onChange={(e) => setDraft((d) => ({
                                            ...d, towns: e.target.checked ? [...d.towns, m.id] : d.towns.filter((x) => x !== m.id),
                                        }))}
                                    />
                                    <Swatch color={m.color} />
                                    {m.display_name}
                                </label>
                            ))}
                        </div>
                    </fieldset>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                        <Select
                            label={t('filter_category')}
                            value={draft.category}
                            onChange={(e) => setDraft((d) => ({ ...d, category: e.target.value }))}
                            options={[{ value: '', label: t('filter_any') },
                                ...Array.from(new Set([...(data?.categories || []), ...(draft.category ? [draft.category] : [])]))
                                    .map((c) => ({ value: c, label: c }))]}
                        />
                        <Select
                            label={t('filter_status')}
                            value={draft.status}
                            onChange={(e) => setDraft((d) => ({ ...d, status: e.target.value }))}
                            options={[{ value: '', label: t('filter_any') }, ...STATUSES.map((s) => ({ value: s, label: statusLabel(s) }))]}
                        />
                        <Input type="date" label={t('filter_from')} value={draft.from} onChange={(e) => setDraft((d) => ({ ...d, from: e.target.value }))} />
                        <Input type="date" label={t('filter_to')} value={draft.to} onChange={(e) => setDraft((d) => ({ ...d, to: e.target.value }))} />
                    </div>
                    <div className="flex justify-end gap-3">
                        <Button type="button" variant="ghost" onClick={resetFilters}>{t('filter_reset')}</Button>
                        <Button type="submit" isLoading={loading}>{t('filter_apply')}</Button>
                    </div>
                </form>
                </details>
            </Card>

            <p role="status" className="text-center text-white/60">
                {loading ? t('loading') : error ? '' : data ? t('requests_count', { n: data.counts.total }) : ''}
            </p>
            {error && <div role="alert" className="p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-200">{error}</div>}

            {data && (
                <>
                    <ul className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3" aria-label={t('by_town')}>
                        {data.members.map((m) => (
                            <li key={m.id}>
                                <Card className="h-full !p-4">
                                    <div className="flex items-center justify-between gap-3">
                                        <span className="flex items-center gap-2 font-semibold text-white min-w-0">
                                            <Swatch color={m.color} />
                                            <span className="truncate">{m.display_name}</span>
                                        </span>
                                        <Chip tone={STATE_TONE[m.state] || 'neutral'} size="sm">{t(`state_${m.state}`)}</Chip>
                                    </div>
                                    <p className="text-sm text-white/60 mt-2">
                                        {m.state === 'ok' && t('requests_count', { n: m.count })}
                                        {m.state === 'ok' && m.truncated && ` ${t('state_truncated')}`}
                                        {m.state === 'not_shared' && t('state_not_shared_body', { town: m.display_name })}
                                        {m.state === 'unavailable' && t('state_unavailable_body', { town: m.display_name })}
                                        {m.state === 'misconfigured' && t('state_misconfigured_body')}
                                    </p>
                                </Card>
                            </li>
                        ))}
                    </ul>

                    {mapProviderReady(maps) && (
                        <div className="glass-card rounded-3xl border border-white/10 overflow-hidden">
                            <div className="flex flex-col gap-4 p-5 sm:p-6 sm:flex-row sm:items-center sm:justify-between border-b border-white/10">
                                <div className="flex items-start gap-3 min-w-0">
                                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-primary-400/30 bg-primary-500/15 text-primary-200" aria-hidden="true">
                                        <MapIcon className="h-5 w-5" />
                                    </span>
                                    <p className="text-sm text-white/60 self-center">{t('county_map')}</p>
                                </div>
                                <ul className="flex flex-wrap gap-2 sm:justify-end" aria-label={t('by_status')}>
                                    {STATUSES.map((s) => (
                                        <li key={s}><Chip tone={STATUS_TONE[s]} size="sm">{data.counts.by_status[s] || 0} {statusLabel(s)}</Chip></li>
                                    ))}
                                </ul>
                            </div>
                            <div className="h-[500px]">
                                <StaffDashboardMap
                                    config={mapConfig}
                                    requests={mapRequests}
                                    services={mapServices}
                                    departments={[]}
                                    users={[]}
                                    mapLayers={[]}
                                    defaultCenter={{ lat: config.county.center[0], lng: config.county.center[1] }}
                                    defaultZoom={config.county.zoom}
                                    onRequestSelect={(rid) => {
                                        const url = rid ? urls.get(rid) : undefined;
                                        if (url && /^https?:\/\//.test(url)) window.open(url, '_blank', 'noopener');
                                    }}
                                />
                            </div>
                        </div>
                    )}

                    <section aria-labelledby="fd-list-h" className="space-y-3">
                        <h2 id="fd-list-h" className="text-xl sm:text-2xl font-semibold text-white">{t('list_title')}</h2>
                        {data.requests.length === 0 ? (
                            <p className="text-white/60">{t('list_empty')}</p>
                        ) : (
                            <ul className="space-y-3">
                                {data.requests.slice(0, shown).map((r) => {
                                    const m = memberOf(r.member);
                                    const town = m?.display_name || r.member;
                                    return (
                                        <li key={`${r.member}:${r.id}`}>
                                            <Card className="!p-4">
                                                <div className="flex items-start justify-between gap-3">
                                                    <strong className="text-white">{r.service_name}</strong>
                                                    <Chip tone={STATUS_TONE[r.status]} size="sm">{statusLabel(r.status)}</Chip>
                                                </div>
                                                <p className="text-sm text-white/60 mt-1 flex flex-wrap items-center gap-x-2">
                                                    <Swatch color={m?.color} /> {town} · {fmtDate(r.requested)} · <span className="font-mono">{r.id}</span>
                                                </p>
                                                <p className="text-sm text-white/50">{r.address || (r.lat === null ? t('no_location') : '')}</p>
                                                {/^https?:\/\//.test(r.url) && (
                                                    <a href={r.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 text-sm text-primary-300 hover:text-white mt-2">
                                                        <ExternalLink className="w-4 h-4" aria-hidden="true" />
                                                        {t('view_on', { town })}
                                                    </a>
                                                )}
                                            </Card>
                                        </li>
                                    );
                                })}
                            </ul>
                        )}
                        {data.requests.length > shown && (
                            <Button variant="secondary" className="w-full" onClick={() => setShown((n) => n + PAGE)}>{t('list_more')}</Button>
                        )}
                    </section>
                </>
            )}
        </div>
    );
}
