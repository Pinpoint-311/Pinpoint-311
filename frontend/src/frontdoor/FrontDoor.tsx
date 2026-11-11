import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import SiteHeader from '../components/SiteHeader';
import { api } from '../services/api';
import type { RawMapsConfig } from '../maps';
import { hubApi, type HubConfig } from './hubApi';
import { STRINGS, translator, type Translate } from './strings';
import ReportFlow from './ReportFlow';
import FindView from './FindView';
import CountyView from './CountyView';

/**
 * The county front door: one page on its own domain, built from the town
 * portal's components and fed by the hub's API. "/" reports a problem
 * (Where -> What -> Details -> Done), "/find" looks a reference number up,
 * "/county" shows what the sharing towns have open.
 */

export type View = 'report' | 'find' | 'county';

export function viewFor(path: string): View {
    const p = path.replace(/\/+$/, '');
    return p === '/find' ? 'find' : p === '/county' ? 'county' : 'report';
}

const LANG_KEY = 'hub.lang';

function readLang(): string | null {
    try { return localStorage.getItem(LANG_KEY); } catch { return null; }
}

export default function FrontDoor({ path }: { path: string }) {
    const view = viewFor(path);
    const [config, setConfig] = useState<HubConfig | null>(null);
    const [failed, setFailed] = useState(false);
    const [lang, setLang] = useState('en');
    // undefined while loading, so the map is drawn once with the real settings.
    const [maps, setMaps] = useState<RawMapsConfig | null | undefined>(undefined);

    useEffect(() => {
        hubApi<HubConfig>('/api/config').then((c) => {
            const langs = c.county.languages?.length ? c.county.languages : ['en'];
            const stored = readLang();
            const browser = (navigator.language || 'en').slice(0, 2).toLowerCase();
            setLang(stored && langs.includes(stored) ? stored : langs.includes(browser) ? browser : langs[0]);
            setConfig(c);
        }).catch(() => setFailed(true));
        // The same call the town portal makes; the hub relays it to one member.
        api.getMapsConfig().then((m) => setMaps(m)).catch(() => setMaps(null));
    }, []);

    const t = useMemo(() => {
        const base = translator(lang, config?.strings);
        const county = config?.county.name ?? '';
        const town = config?.members.find((m) => !m.is_county)?.display_name ?? '';
        // The placeholders every page may use, filled once here.
        const translate: Translate = (key, vars = {}) => base(key, { county, town, days: config?.overview_days, max: 3, ...vars });
        return translate;
    }, [lang, config]);

    useEffect(() => {
        document.documentElement.lang = lang;
        const part = t(view === 'find' ? 'nav_find' : view === 'county' ? 'nav_county' : 'nav_report');
        document.title = config ? `${part} · ${t('site_title')}` : part;
    }, [lang, view, t, config]);

    const changeLang = (code: string) => {
        setLang(code);
        try { localStorage.setItem(LANG_KEY, code); } catch { /* private mode */ }
    };

    const langs = config?.county.languages?.length ? config.county.languages : ['en'];
    const nav: [View, string, string][] = [['report', '/', 'nav_report'], ['find', '/find', 'nav_find'], ['county', '/county', 'nav_county']];

    return (
        <div className="min-h-screen flex flex-col overflow-x-clip">
            <SiteHeader
                name={config ? t('site_title') : ''}
                onHome={() => { window.location.assign('/'); }}
                homeLabel={t('nav_report')}
                navLabel={t('nav_label')}
                emergencyNotice={<><strong>{t('emergency_only')}</strong> — {t('emergency_call')} <strong className="text-white">911</strong></>}
            >
                {/* Find and County sit where the portal keeps "Staff Login", in
                    its style, rather than as a row of buttons above the page. */}
                {nav.filter(([v]) => v !== 'report').map(([v, href, key]) => (
                    <a
                        key={v}
                        href={href}
                        aria-current={view === v ? 'page' : undefined}
                        className={`px-2.5 sm:px-3 py-1.5 rounded-lg text-xs md:text-sm font-medium transition-all border no-underline decoration-transparent whitespace-nowrap ${view === v
                            ? 'bg-white/20 border-white/25 text-white'
                            : 'bg-white/10 hover:bg-white/20 border-white/10 hover:border-white/20 text-white/70 hover:text-white'}`}
                    >
                        <span className="sm:hidden">{t(`${key}_short`)}</span>
                        <span className="hidden sm:inline">{t(key)}</span>
                    </a>
                ))}
                {langs.length > 1 && (
                    <>
                        <label htmlFor="fd-lang" className="sr-only">{t('language')}</label>
                        <select
                            id="fd-lang"
                            value={lang}
                            onChange={(e) => changeLang(e.target.value)}
                            className="px-2 sm:px-3 py-1.5 sm:py-2 rounded-lg bg-slate-800/80 hover:bg-slate-700/80 border border-white/10 text-white text-sm font-medium shadow-lg"
                        >
                            {langs.map((code) => (
                                <option key={code} value={code} className="bg-primary-950 text-white">
                                    {STRINGS[code]?.lang_name || code}
                                </option>
                            ))}
                        </select>
                    </>
                )}
            </SiteHeader>

            {config?.county.demo_banner && (
                /* In the portal's own notice style: dark, not a bright strip. The
                   header above is glass, and a yellow band scrolling under it
                   showed through as a smear. */
                <div role="note" className="bg-sky-500/15 border-b border-sky-400/25 text-sky-100 text-sm text-center px-4 py-2">
                    {config.county.demo_banner}
                </div>
            )}

            <main id="main-content" tabIndex={-1} className="flex-1 px-4 py-8 md:px-8 max-w-6xl mx-auto w-full focus:outline-none">

                {failed ? (
                    <div role="alert" className="max-w-xl mx-auto flex items-start gap-3 p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-200">
                        <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" aria-hidden="true" />
                        <p>{t('error_network')}</p>
                    </div>
                ) : !config || maps === undefined ? (
                    <p role="status" className="text-center text-white/60">{t('loading')}</p>
                ) : view === 'find' ? (
                    <FindView config={config} t={t} lang={lang} maps={maps} />
                ) : view === 'county' ? (
                    <CountyView config={config} t={t} lang={lang} maps={maps} />
                ) : (
                    <ReportFlow config={config} t={t} lang={lang} maps={maps} />
                )}
            </main>

            <footer className="glass-sidebar py-6 px-4 mt-auto">
                <div className="max-w-6xl mx-auto flex flex-col items-center gap-2 text-center">
                    <p className="text-white/60 text-sm">{t('footer')}</p>
                    <p className="text-white/40 text-xs">
                        <a href="https://pinpoint311.org" target="_blank" rel="noopener noreferrer" className="hover:text-white/80" data-no-translate>
                            {t('footer_powered')}
                        </a>
                        <span className="mx-2 text-white/20" aria-hidden="true">•</span>
                        <a href="/third-party-licenses.txt" className="hover:text-white/80">Notices</a>
                    </p>
                </div>
            </footer>
        </div>
    );
}
