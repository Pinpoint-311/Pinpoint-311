import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type React from 'react';
import { motion } from 'framer-motion';
import { ArrowLeft, ArrowRight, MapPin, Search, Send } from 'lucide-react';
import { Button, Card, Input, Textarea } from '../components/ui';
import LocationPicker from '../components/LocationPicker';
import PhotoUpload from '../components/PhotoUpload';
import CustomQuestionFields from '../components/CustomQuestionFields';
import RedirectNotice, { type RedirectContact } from '../components/RedirectNotice';
import CategoryCard, { CategoryGridSkeleton, CATEGORY_GRID_CLASS } from '../components/CategoryCard';
import SuccessCard, { SUCCESS_ACTION_CLASS } from '../components/SuccessCard';
import { categoryIconFor, suggestCategoryIcon } from '../components/categoryIcons';
import { usePhotoAttachments } from '../hooks/usePhotoAttachments';
import { useAnnounce } from '../context/AccessibilityContext';
import { filterPhoneInput } from '../utils/phone';
import { resolveMapProviderConfig } from '../maps';
import type { CustomQuestion } from '../types';
import {
    hubApi, HubError, type Attribute, type Contact, type Member, type Resolved, type Route, type Service, type SubmitResult,
} from './hubApi';
import { Swatch, errorText, type PageProps } from './shared';
import { shrinkPhoto } from './shrinkPhoto';

type Step = 'where' | 'what' | 'details' | 'done';
type Place = { address: string; lat: number | null; lng: number | null };
type FileRoute = Extract<Route, { action: 'file' }>;
type AgencyRoute = Extract<Route, { action: 'agency' }>;

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_RE = /^[0-9+()\-.\s xX]*$/; // what the hub accepts
const EMPTY_FORM = { description: '', first_name: '', last_name: '', email: '', phone: '' };

/** A town's Open311 question as the portal's CustomQuestionFields asks it. */
function asQuestion(a: Attribute): CustomQuestion {
    const options = a.values.map((v) => v.name);
    const type: CustomQuestion['type'] = a.datatype === 'multivaluelist' ? 'checkbox'
        : a.datatype === 'singlevaluelist' ? (options.length <= 4 ? 'radio' : 'select')
            : a.datatype === 'number' ? 'number'
                : a.datatype === 'datetime' ? 'date'
                    : a.datatype === 'text' ? 'textarea' : 'text';
    return { id: a.code.replace(/[^A-Za-z0-9_-]/g, '_'), label: a.label, type, options, required: a.required, placeholder: a.placeholder || undefined };
}

/** The portal keys answers by the option's name; Open311 wants the value's key. */
function answerFor(a: Attribute, raw: string | string[] | undefined): string | string[] | null {
    const key = (name: string) => a.values.find((v) => v.name === name)?.key ?? name;
    if (Array.isArray(raw)) return raw.length ? raw.map(key) : null;
    const text = String(raw ?? '').trim();
    if (!text) return null;
    if (a.datatype === 'singlevaluelist') return key(text);
    return a.datatype === 'number' ? text.replace(',', '.') : text;
}

function contactsOf(c: { name?: string | null; phone?: string | null; email?: string | null; url?: string | null }[]): RedirectContact[] {
    return c.map((x) => ({ name: x.name || undefined, phone: x.phone || undefined, email: x.email || undefined, url: x.url || undefined }));
}

/** The blocked town's sentence, then its note. A note is either a sentence of
 *  its own ("The Municipal Building is temporarily closed; ...") or a label for
 *  the line to call ("Borough Hall"), which run on after the title read as
 *  "...isn't part of this service yet Borough Hall". */
export function blockedMessage(t: PageProps['t'], town: string, note?: string | null): string {
    const title = `${t('blocked_title', { town })}.`;
    const n = note?.trim();
    if (!n) return title;
    return `${title} ${/[.!?]$/.test(n) ? n : t('blocked_contact', { note: n })}`;
}

export default function ReportFlow({ config, t, lang, maps }: PageProps) {
    const announce = useAnnounce();
    const mapConfig = useMemo(() => resolveMapProviderConfig(maps), [maps]);
    const limits = config.limits;

    const [step, setStep] = useState<Step>('where');
    const [place, setPlace] = useState<Place>({ address: '', lat: null, lng: null });
    const [resolved, setResolved] = useState<Resolved | null>(null);
    const [resolveError, setResolveError] = useState<string | null>(null);
    const [source, setSource] = useState<{ member: Member; scope: 'all' | 'road' } | null>(null);
    const [services, setServices] = useState<Service[] | null>(null);
    const [servicesError, setServicesError] = useState<string | null>(null);
    const [query, setQuery] = useState('');
    const [routing, setRouting] = useState(false);
    const [routeError, setRouteError] = useState<string | null>(null);
    const [agency, setAgency] = useState<{ route: AgencyRoute; service: Service } | null>(null);
    const [route, setRoute] = useState<{ r: FileRoute; picked: Service } | null>(null);
    const [form, setForm] = useState(EMPTY_FORM);
    const [answers, setAnswers] = useState<Record<string, string | string[]>>({});
    const [errors, setErrors] = useState<Record<string, string>>({});
    const [summary, setSummary] = useState<{ fieldId: string; message: string }[]>([]);
    const [submitting, setSubmitting] = useState(false);
    const [submitError, setSubmitError] = useState<{ text: string; list?: string[] } | null>(null);
    const [result, setResult] = useState<SubmitResult | null>(null);
    const photos = usePhotoAttachments();

    // ---- steps: each forward step is a history entry, so Back walks them.
    const headingRef = useRef<HTMLHeadingElement>(null);
    const focusNext = useRef(false);
    const go = useCallback((next: Step) => {
        focusNext.current = true;
        history.pushState({ fdStep: next }, '');
        setStep(next);
        window.scrollTo({ top: 0 });
    }, []);
    useEffect(() => {
        if (!focusNext.current) return;
        focusNext.current = false;
        headingRef.current?.focus();
        announce(t('step_of', { n: ['where', 'what', 'details', 'done'].indexOf(step) + 1, name: t(`step_${step}`) }));
        // Only on a step change.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [step]);

    const reset = useCallback(() => {
        setPlace({ address: '', lat: null, lng: null });
        setResolved(null); setSource(null); setServices(null); setAgency(null); setRoute(null);
        setForm((f) => ({ ...EMPTY_FORM, first_name: f.first_name, last_name: f.last_name, email: f.email, phone: f.phone }));
        setAnswers({}); setErrors({}); setSummary([]); setSubmitError(null); setResult(null);
        photos.reset();
        // photos.reset is stable in behaviour; the hook returns a new object each render.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const resultRef = useRef(result);
    resultRef.current = result;
    useEffect(() => {
        history.replaceState({ fdStep: 'where' }, '');
        const onPop = (e: PopStateEvent) => {
            let next: Step = e.state?.fdStep || 'where';
            if (resultRef.current && next !== 'done') {
                // A sent report is not re-sendable by going back.
                reset();
                next = 'where';
                history.replaceState({ fdStep: 'where' }, '');
            }
            focusNext.current = true;
            setStep(next);
        };
        window.addEventListener('popstate', onPop);
        return () => window.removeEventListener('popstate', onPop);
    }, [reset]);
    // A step whose state is gone (a reload, a stale entry) falls back to the first.
    const shown: Step = step === 'what' && !source ? 'where'
        : step === 'details' && !route ? (source ? 'what' : 'where')
            : step === 'done' && !result ? 'where' : step;

    // ---- where
    const resolveSeq = useRef(0);
    const onPlace = useCallback((next: Place) => {
        setPlace(next);
        setResolved(null);
        setResolveError(null);
        setSource(null);
        setRoute(null);
        if (next.lat == null || next.lng == null) return;
        const seq = ++resolveSeq.current;
        hubApi<Resolved>('/api/resolve', { params: { lat: next.lat.toFixed(6), lng: next.lng.toFixed(6) } })
            .then((r) => {
                if (seq !== resolveSeq.current) return;
                setResolved(r);
                const town = r.member?.display_name || r.non_member?.display_name || r.municipality || '';
                announce(r.status === 'member' ? t('handled_by', { town })
                    : r.status === 'non_member' ? t('blocked_title', { town }) : t('outside_title'));
            })
            .catch((err) => { if (seq === resolveSeq.current) setResolveError(errorText(err, t)); });
    }, [announce, t]);

    const placeText = (): string => {
        const r = resolved;
        const road = r?.road?.name || r?.road_offer?.road_name;
        if (place.address && !/^-?\d+\.\d+, -?\d+\.\d+$/.test(place.address)) return place.address;
        if (road && r?.municipality) return `${t('near')} ${road}, ${r.municipality}`;
        return place.lat != null && place.lng != null
            ? `${t('pinned_location')} (${place.lat.toFixed(5)}, ${place.lng.toFixed(5)})` : '';
    };

    // ---- what
    const loadServices = useCallback((src: { member: Member; scope: 'all' | 'road' }) => {
        setServices(null);
        setServicesError(null);
        hubApi<{ services: Service[] }>(`/api/services/${encodeURIComponent(src.member.id)}`, { params: { scope: src.scope === 'road' ? 'road' : null } })
            .then((d) => { setServices(d.services || []); announce(t('what_count', { n: (d.services || []).length })); })
            .catch((err) => {
                setServicesError(err instanceof HubError && err.status === 502 && src.member.phone
                    ? t('what_unavailable', { town: src.member.display_name, phone: src.member.phone })
                    : err instanceof HubError && err.status === 502 ? t('what_unavailable_nophone', { town: src.member.display_name })
                        : errorText(err, t));
            });
    }, [announce, t]);

    const chooseSource = (member: Member, scope: 'all' | 'road') => {
        const same = source?.member.id === member.id && source.scope === scope && services;
        const src = { member, scope };
        setSource(src);
        setAgency(null);
        setRouteError(null);
        setQuery('');
        if (!same) loadServices(src);
        go('what');
    };

    const pickService = async (service: Service) => {
        if (routing || !source || place.lat == null || place.lng == null) return;
        setRouting(true);
        setRouteError(null);
        announce(t('routing'));
        try {
            const r = await hubApi<Route>('/api/route', {
                method: 'POST',
                body: { lat: place.lat, lng: place.lng, member: source.member.id, service_code: service.service_code },
            });
            if (r.action === 'agency') {
                setAgency({ route: r, service });
                announce(t('agency_title', { agency: r.agency.name }));
                return;
            }
            if (!route || route.r.member.id !== r.member.id || route.r.service_code !== r.service_code) {
                setAnswers({});
                setErrors({});
                setSummary([]);
            }
            setRoute({ r, picked: service });
            setSubmitError(null);
            go('details');
        } catch (err) {
            const m = err instanceof HubError ? (err.body.member as Member | undefined) : undefined;
            setRouteError(err instanceof HubError && err.status === 502 && m
                ? (m.phone ? t('what_unavailable', { town: m.display_name, phone: m.phone }) : t('what_unavailable_nophone', { town: m.display_name }))
                : errorText(err, t));
        } finally {
            setRouting(false);
        }
    };

    // ---- details
    const svc = route?.r.service;
    const attrs = svc?.attributes || [];
    const questions = attrs.map(asQuestion);
    const fieldIdFor = (id: string) => `field-custom-${id}`;

    const validate = (): Record<string, string> => {
        const e: Record<string, string> = {};
        const desc = form.description.trim();
        if (desc.length < limits.description_min) e.description = t('description_short', { min: limits.description_min });
        else if (desc.length > limits.description_max) e.description = t('description_long', { max: limits.description_max });
        questions.forEach((q) => {
            const v = answers[q.label];
            const empty = v === undefined || (Array.isArray(v) ? v.length === 0 : !String(v).trim());
            if (q.required && empty) e[`custom_${q.id}`] = `${q.label}: ${t('field_required')}`;
            else if (!empty && q.type === 'number' && !/^-?\d+([.,]\d+)?$/.test(String(v).trim())) e[`custom_${q.id}`] = `${q.label}: ${t('field_number')}`;
        });
        if (form.email.trim() && !EMAIL_RE.test(form.email.trim())) e.email = t('email_bad');
        if (!PHONE_RE.test(form.phone)) e.phone = t('phone_bad');
        return e;
    };

    const showErrors = (e: Record<string, string>) => {
        setErrors(e);
        setSummary(Object.entries(e).map(([k, message]) => ({
            fieldId: k.startsWith('custom_') ? fieldIdFor(k.slice(7)) : `field-${k}`, message,
        })));
    };
    const summaryRef = useRef<HTMLDivElement>(null);
    const submitAlertRef = useRef<HTMLDivElement>(null);
    useEffect(() => { if (summary.length) summaryRef.current?.focus(); }, [summary]);
    useEffect(() => { if (submitError) submitAlertRef.current?.focus(); }, [submitError]);

    const serverFieldErrors = (fields: { field: string; message: string }[] = []) => {
        const out: Record<string, string> = {};
        for (const f of fields) {
            const name = String(f.field || '');
            const q = name.startsWith('attribute:') ? attrs.find((a) => a.code === name.slice(10)) : undefined;
            if (q) out[`custom_${asQuestion(q).id}`] = f.message;
            else if (name === 'email' || name === 'description' || name === 'phone') out[name] = f.message;
            else out.description = out.description || f.message;
        }
        return out;
    };

    const handleSubmitError = (err: unknown) => {
        const b: SubmitResult = err instanceof HubError ? (err.body as SubmitResult) : ({} as SubmitResult);
        const m = b.member || route!.r.member;
        const unavailable = (key: string) => (m.phone ? t(key, { town: m.display_name, phone: m.phone }) : t(`${key}_nophone`, { town: m.display_name }));
        switch (b.outcome) {
            case 'redirected':
            case 'agency':
                setResult(b);
                go('done');
                return;
            case 'route_changed':
                if (b.route && b.route.action === 'file') setRoute({ r: b.route, picked: route!.picked });
                setSubmitError({ text: t('route_changed') });
                return;
            case 'invalid': {
                const fe = serverFieldErrors(b.fields);
                if (Object.keys(fe).length) showErrors(fe);
                else setSubmitError({ text: b.message || t('error_generic') });
                return;
            }
            case 'rejected':
                setSubmitError({ text: t('submit_rejected', { town: m.display_name }), list: b.messages || [] });
                return;
            case 'busy':
                setSubmitError({ text: t('submit_busy', { town: m.display_name }) });
                return;
            case 'error':
                setSubmitError({ text: t('submit_config', { town: m.display_name, phone: m.phone || '' }) });
                return;
            case 'unavailable':
                setSubmitError({ text: b.maybe_filed && m.phone ? t('submit_maybe', { town: m.display_name, phone: m.phone }) : unavailable('submit_unavailable') });
                return;
            default:
                if (err instanceof HubError && err.status === 422 && b.fields) { showErrors(serverFieldErrors(b.fields)); return; }
                if (err instanceof HubError && err.status === 502 && b.member) { setSubmitError({ text: unavailable('submit_unavailable') }); return; }
                setSubmitError({ text: errorText(err, t) });
        }
    };

    const submit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (submitting || photos.stillChecking || !route || !source || place.lat == null || place.lng == null) return;
        setSubmitError(null);
        const problems = validate();
        showErrors(problems);
        if (Object.keys(problems).length) return;
        if (photos.blocked.length) { setSubmitError({ text: t('photos_blocked_submit') }); return; }

        setSubmitting(true);
        announce(t('submitting'));
        try {
            // Photos go inline (the town screens them again when it files the
            // report), shrunk the way the hub accepts them.
            let shrunk: string[];
            try {
                shrunk = await Promise.all(photos.photos.filter((p) => p.state !== 'blocked').slice(0, limits.photos_max)
                    .map((p) => shrinkPhoto(p.original, 1600, limits.photo_bytes_max)));
            } catch {
                setSubmitError({ text: t('photos_shrink_failed') });
                return;
            }
            const attributes: Record<string, string | string[]> = {};
            attrs.forEach((a) => {
                const v = answerFor(a, answers[asQuestion(a).label]);
                if (v !== null) attributes[a.code] = v;
            });
            const res = await hubApi<SubmitResult>('/api/submit', {
                method: 'POST',
                body: {
                    lat: place.lat, lng: place.lng,
                    member: source.member.id, service_code: route.picked.service_code,
                    target_member: route.r.member.id, target_service_code: route.r.service_code,
                    description: form.description.trim(), attributes, photos: shrunk,
                    first_name: form.first_name.trim() || null, last_name: form.last_name.trim() || null,
                    email: form.email.trim() || null, phone: form.phone.trim() || null,
                    address: placeText() || null, language: lang,
                },
            });
            setResult(res);
            go('done');
        } catch (err) {
            handleSubmitError(err);
        } finally {
            setSubmitting(false);
        }
    };

    // ---- render
    const h1 = 'focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70 rounded-lg';
    const hero = (title: string, sub?: React.ReactNode) => (
        <div className="text-center space-y-6 pt-4 sm:pt-6 md:pt-8">
            <h1 ref={headingRef} tabIndex={-1} className={`text-4xl md:text-5xl lg:text-6xl font-bold text-gradient ${h1}`}>{title}</h1>
            {sub && <div className="text-lg text-white/60 max-w-xl mx-auto">{sub}</div>}
        </div>
    );
    const backButton = (
        <button type="button" onClick={() => history.back()} className="btn-outline btn-outline-md">
            <ArrowLeft className="w-5 h-5" />
            <span>{t('back')}</span>
        </button>
    );
    const alertBox = (text: string, extra?: React.ReactNode) => (
        <div role="alert" className="p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-200 space-y-3">
            <p>{text}</p>
            {extra}
        </div>
    );

    if (shown === 'where') {
        const r = resolved;
        const town = r?.non_member?.display_name || r?.municipality || '';
        return (
            <motion.div key="where" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="space-y-8">
                {hero(t('where_title'), t('where_intro'))}
                <div className="max-w-2xl mx-auto space-y-6">
                    <Card>
                        <LocationPicker
                            config={mapConfig}
                            defaultCenter={{ lat: config.county.center[0], lng: config.county.center[1] }}
                            defaultZoom={config.county.zoom}
                            value={place}
                            onChange={onPlace}
                            placeholder={t('address_hint')}
                        />
                    </Card>

                    {place.address && place.lat == null && (
                        <p className="text-sm text-white/60 text-center">{t('pick_from_list')}</p>
                    )}
                    {resolveError && alertBox(resolveError)}
                    {place.lat != null && !r && !resolveError && (
                        <Card><p role="status" className="text-white/70">{t('checking')}</p></Card>
                    )}
                    {r?.status === 'outside' && (
                        <div className="p-5 rounded-2xl bg-amber-500/15 border border-amber-500/30 space-y-1">
                            <h2 className="text-lg font-semibold text-amber-100">{t('outside_title')}</h2>
                            <p className="text-amber-100/80">{t('outside_body')}</p>
                        </div>
                    )}
                    {r?.status === 'member' && r.member && (
                        <Card>
                            <div className="flex flex-col sm:flex-row sm:items-center gap-4">
                                <div className="flex-1 min-w-0">
                                    <p className="text-sm text-white/50">{placeText()}</p>
                                    <p className="text-lg font-semibold text-white flex items-center gap-2 mt-1">
                                        <Swatch color={r.member.color} />
                                        {t('handled_by', { town: r.member.display_name })}
                                    </p>
                                </div>
                                <Button onClick={() => chooseSource(r.member!, 'all')} rightIcon={<ArrowRight className="w-5 h-5" />}>
                                    {t('continue')}
                                </Button>
                            </div>
                        </Card>
                    )}
                    {r?.status === 'non_member' && (
                        <RedirectNotice
                            variant="service"
                            jurisdiction={town}
                            message={blockedMessage(t, town, r.non_member?.note)}
                            contacts={contactsOf([{
                                name: town, phone: r.non_member?.phone, email: r.non_member?.email,
                                url: r.non_member?.tool_url || r.non_member?.website,
                            }])}
                        />
                    )}
                    {r?.road_offer && (
                        <Card>
                            <h2 className="text-lg font-semibold text-white">
                                {r.road_offer.road_name ? t('road_offer_title', { road: r.road_offer.road_name }) : t('road_offer_title_generic')}
                            </h2>
                            <p className="text-white/60 mt-1 mb-4">{t('road_offer_body', { owner: r.road_offer.display_name })}</p>
                            <Button className="w-full" onClick={() => chooseSource(r.road_offer!, 'road')}>
                                {t('road_offer_button', { owner: r.road_offer.display_name })}
                            </Button>
                        </Card>
                    )}
                </div>
            </motion.div>
        );
    }

    if (shown === 'what' && source) {
        const m = source.member;
        const q = query.trim().toLowerCase();
        const filtered = (services || []).filter((s) => !q || `${s.service_name} ${s.description || ''}`.toLowerCase().includes(q));
        return (
            <motion.div key="what" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="space-y-8">
                {backButton}
                {hero(t('what_title'), !agency && (
                    <span className="inline-flex items-center gap-2">
                        <Swatch color={m.color} />
                        {source.scope === 'road' ? t('road_offer_body', { owner: m.display_name }) : t('handled_by', { town: m.display_name })}
                    </span>
                ))}
                {agency ? (
                    <div className="max-w-2xl mx-auto space-y-4">
                        <RedirectNotice
                            variant="road"
                            jurisdiction={agency.route.agency.name}
                            message={agency.route.agency.note || undefined}
                            contacts={contactsOf([{ name: agency.route.agency.name, phone: agency.route.agency.phone, url: agency.route.agency.url }])}
                            roadName={agency.route.road?.name}
                            serviceName={agency.service.service_name}
                        />
                        <p className="text-center text-white/60">{t('not_sent')}</p>
                        <Button variant="secondary" className="w-full" onClick={() => { setAgency(null); headingRef.current?.focus(); }}>
                            {t('agency_other')}
                        </Button>
                    </div>
                ) : servicesError ? (
                    <div className="max-w-xl mx-auto">
                        {alertBox(servicesError, <Button variant="secondary" onClick={() => loadServices(source)}>{t('try_again')}</Button>)}
                    </div>
                ) : !services ? (
                    <CategoryGridSkeleton label={t('loading')} text={t('what_loading', { town: m.display_name })} />
                ) : (
                    <>
                        <div className="max-w-md mx-auto">
                            <div className="relative">
                                <label htmlFor="fd-service-search" className="sr-only">{t('what_filter')}</label>
                                <Search className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-white/70 pointer-events-none z-10" aria-hidden="true" />
                                <input
                                    id="fd-service-search"
                                    type="text"
                                    placeholder={t('what_filter')}
                                    value={query}
                                    onChange={(e) => setQuery(e.target.value)}
                                    className="glass-input pl-12"
                                    aria-describedby="fd-search-count"
                                />
                            </div>
                            <p id="fd-search-count" className="sr-only" aria-live="polite">
                                {filtered.length ? t('what_count', { n: filtered.length }) : t('what_none')}
                            </p>
                        </div>
                        {routeError && <div className="max-w-xl mx-auto">{alertBox(routeError)}</div>}
                        {routing && <p role="status" className="text-center text-white/70">{t('routing')}</p>}
                        <div className={CATEGORY_GRID_CLASS} aria-busy={routing || undefined}>
                            {filtered.map((s) => (
                                <CategoryCard
                                    key={s.service_code}
                                    name={s.service_name}
                                    description={s.description}
                                    icon={s.icon || suggestCategoryIcon(s.service_name, s.service_code, s.description)}
                                    onSelect={() => { void pickService(s); }}
                                />
                            ))}
                        </div>
                        {filtered.length === 0 && <p className="text-center py-12 text-white/60">{t('what_none')}</p>}
                    </>
                )}
            </motion.div>
        );
    }

    if (shown === 'details' && route && svc) {
        const m = route.r.member;
        const Icon = categoryIconFor(svc.icon || route.picked.icon || suggestCategoryIcon(svc.service_name, svc.service_code, svc.description));
        return (
            <motion.div key="details" initial={{ opacity: 0, x: 50 }} animate={{ opacity: 1, x: 0 }} className="max-w-2xl mx-auto space-y-6">
                {backButton}
                <div className="flex items-center gap-4 p-4 glass-card">
                    <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-primary-500/30 to-primary-600/30 flex items-center justify-center text-primary-300 shrink-0">
                        <Icon className="w-6 h-6 sm:w-8 sm:h-8" />
                    </div>
                    <div className="min-w-0">
                        <h1 ref={headingRef} tabIndex={-1} className={`text-lg font-semibold text-white ${h1}`}>{svc.service_name}</h1>
                        <p className="text-sm text-white/60 flex items-center gap-2">
                            <Swatch color={m.color} />
                            {route.r.changed && route.r.reason === 'road_owner'
                                ? t('road_rerouted', { owner: m.display_name })
                                : t('handled_by', { town: m.display_name })}
                        </p>
                    </div>
                </div>

                <form onSubmit={submit} noValidate className="space-y-6">
                    <Card>
                        <div className="space-y-5">
                            <Textarea
                                id="field-description"
                                label={t('description_label')}
                                helperText={t('description_hint', { min: limits.description_min })}
                                value={form.description}
                                maxLength={limits.description_max}
                                onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                                error={errors.description}
                                errorAsAlert={false}
                                required
                            />
                            <div className="flex items-center gap-3 p-4 rounded-xl bg-white/5 border border-white/10">
                                <MapPin className="w-5 h-5 shrink-0 text-primary-400" aria-hidden="true" />
                                <div className="min-w-0 flex-1">
                                    <p className="text-xs uppercase tracking-wider text-white/50">{t('location')}</p>
                                    <p className="text-sm text-white">{placeText()}</p>
                                </div>
                                <button type="button" className="text-sm text-white/80 underline hover:text-white" onClick={() => history.go(-2)}>
                                    {t('change')}
                                </button>
                            </div>
                            <PhotoUpload
                                previewUrls={photos.previewUrls}
                                statuses={photos.statuses}
                                onAdd={photos.add}
                                onRemove={photos.remove}
                                maxPhotos={limits.photos_max}
                                label={`${t('photos_label')} ${t('optional')}`}
                            />
                        </div>
                    </Card>

                    {questions.length > 0 && (
                        <Card>
                            <h3 className="text-lg font-semibold text-white mb-4">{t('questions', { town: m.display_name })}</h3>
                            <div className="space-y-4">
                                <CustomQuestionFields
                                    questions={questions}
                                    answers={answers}
                                    onChange={(label, value) => setAnswers((a) => ({ ...a, [label]: value }))}
                                    errors={errors}
                                    fieldId={fieldIdFor}
                                />
                            </div>
                        </Card>
                    )}

                    <Card>
                        <h3 className="text-lg font-semibold text-white mb-1">{t('contact_title')}</h3>
                        <p className="text-sm text-white/60 mb-4">{t('contact_hint', { town: m.display_name })}</p>
                        <div className="space-y-4">
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                                <Input label={t('first_name')} autoComplete="given-name" maxLength={100} value={form.first_name}
                                    onChange={(e) => setForm((f) => ({ ...f, first_name: e.target.value }))} />
                                <Input label={t('last_name')} autoComplete="family-name" maxLength={100} value={form.last_name}
                                    onChange={(e) => setForm((f) => ({ ...f, last_name: e.target.value }))} />
                            </div>
                            <Input id="field-email" label={t('email')} type="email" autoComplete="email" maxLength={254}
                                helperText={t('email_hint')} value={form.email} error={errors.email} errorAsAlert={false}
                                onChange={(e) => setForm((f) => ({ ...f, email: e.target.value }))} />
                            <Input id="field-phone" label={t('phone')} type="tel" inputMode="tel" autoComplete="tel" maxLength={40}
                                value={form.phone} error={errors.phone} errorAsAlert={false}
                                onChange={(e) => setForm((f) => ({ ...f, phone: filterPhoneInput(e.target.value) }))} />
                        </div>
                    </Card>

                    {summary.length > 0 && (
                        <div
                            ref={summaryRef}
                            tabIndex={-1}
                            aria-labelledby="fd-error-summary"
                            className="p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70"
                        >
                            <h3 id="fd-error-summary" className="font-semibold text-red-100">{t('errors_title')}</h3>
                            <ul className="mt-2 space-y-1 list-disc list-inside">
                                {summary.map(({ fieldId, message }) => (
                                    <li key={fieldId}>
                                        <a href={`#${fieldId}`} className="underline" onClick={(e) => {
                                            const el = document.getElementById(fieldId);
                                            if (!el) return;
                                            e.preventDefault();
                                            el.focus();
                                            el.scrollIntoView({ block: 'center' });
                                        }}>{message}</a>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}

                    {submitError && (
                        <div ref={submitAlertRef} tabIndex={-1} role="alert" className="p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-200 focus:outline-none">
                            <p>{submitError.text}</p>
                            {submitError.list && submitError.list.length > 0 && (
                                <ul className="mt-2 list-disc list-inside">{submitError.list.map((x) => <li key={x}>{x}</li>)}</ul>
                            )}
                        </div>
                    )}

                    <Button
                        type="submit"
                        size="lg"
                        className="w-full"
                        isLoading={submitting || photos.stillChecking}
                        disabled={photos.stillChecking}
                        rightIcon={<Send className="w-5 h-5" />}
                    >
                        {photos.stillChecking ? t('photos_checking') : submitting ? t('submitting') : t('submit')}
                    </Button>
                </form>
            </motion.div>
        );
    }

    if (shown === 'done' && result) {
        const another = (
            <Button size="lg" variant="secondary" className="w-full" onClick={() => {
                reset();
                history.replaceState({ fdStep: 'where' }, '');
                focusNext.current = true;
                setStep('where');
            }}>
                {t('done_another')}
            </Button>
        );
        if (result.outcome === 'filed' && result.member) {
            const m = result.member;
            return (
                <motion.div key="done" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} className="max-w-lg mx-auto text-center space-y-8 py-12">
                    <SuccessCard
                        headingRef={headingRef}
                        title={t('done_title')}
                        message={t('done_body', { town: m.display_name })}
                        requestId={result.service_request_id}
                        idLabel={`${t('done_ref')}: `}
                    >
                        <p className="text-sm text-white/50">{t('done_save', { town: m.display_name })}</p>
                        {result.notice && (
                            <p className="text-left mx-auto max-w-md px-4 py-3 rounded-lg bg-white/5 border border-white/10 text-sm text-white/70">
                                {t('done_notice', { town: m.display_name })} {result.notice}
                            </p>
                        )}
                    </SuccessCard>
                    <div className="space-y-3">
                        {result.track_url && /^https?:\/\//.test(result.track_url) && (
                            <a href={result.track_url} target="_blank" rel="noopener noreferrer" className={SUCCESS_ACTION_CLASS}>
                                <Search className="w-5 h-5" aria-hidden="true" />
                                {t('done_track', { town: m.display_name })}
                            </a>
                        )}
                        {another}
                    </div>
                </motion.div>
            );
        }
        // Not filed: the town's own rules (409) or a state road / authority.
        const m = result.member;
        const a = result.agency;
        const road = typeof result.road === 'string' ? result.road : result.road?.name;
        const contacts: Contact[] = a ? [{ name: a.name, phone: a.phone, url: a.url }] : (result.contacts || []);
        return (
            <motion.div key="done" initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="max-w-2xl mx-auto space-y-6">
                <h1 ref={headingRef} tabIndex={-1} className={`text-3xl font-bold text-white text-center ${h1}`}>{t('redirect_title')}</h1>
                <RedirectNotice
                    variant="road"
                    jurisdiction={a?.name || result.jurisdiction}
                    message={(a ? a.note : result.message) || undefined}
                    contacts={contactsOf(contacts)}
                    roadName={road}
                    serviceName={route?.r.service.service_name || route?.picked.service_name}
                />
                <p className="text-center text-white/60">
                    {!a && m?.phone ? t('redirect_fallback', { town: m.display_name, phone: m.phone }) : t('not_sent')}
                </p>
                {another}
            </motion.div>
        );
    }
    return null;
}
