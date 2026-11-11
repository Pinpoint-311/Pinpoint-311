import { useEffect, useRef, useState } from 'react';
import type React from 'react';
import { ExternalLink, Search } from 'lucide-react';
import { Button, Card, Input } from '../components/ui';
import { useAnnounce } from '../context/AccessibilityContext';
import { hubApi, HubError, type Member } from './hubApi';
import { Swatch, errorText, type PageProps } from './shared';

const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$/;

type Found = { service_request_id: string; member: Member; track_url: string };

/** "Find my request": a reference number, and the town's own page for it. */
export default function FindView({ t }: PageProps) {
    const announce = useAnnounce();
    const [id, setId] = useState(() => (new URLSearchParams(window.location.search).get('id') || '').slice(0, 64));
    const [fieldError, setFieldError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [last, setLast] = useState<{ kind: 'found'; data: Found } | { kind: 'missing' } | { kind: 'error'; message: string } | null>(null);
    const resultRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    const lookup = async (raw: string) => {
        const value = raw.trim();
        setFieldError(null);
        if (!ID_RE.test(value)) {
            setFieldError(t('find_bad'));
            inputRef.current?.focus();
            return;
        }
        setBusy(true);
        try {
            setLast({ kind: 'found', data: await hubApi<Found>('/api/find', { params: { id: value } }) });
        } catch (err) {
            setLast(err instanceof HubError && err.status === 404 ? { kind: 'missing' } : { kind: 'error', message: errorText(err, t) });
        } finally {
            setBusy(false);
        }
    };

    useEffect(() => {
        if (id) void lookup(id);
        // Only a reference number that arrived in the link.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);
    useEffect(() => {
        if (!last || !resultRef.current) return;
        resultRef.current.focus();
        announce(resultRef.current.textContent?.slice(0, 300) || '');
    }, [last, announce]);

    const onSubmit = (e: React.FormEvent) => { e.preventDefault(); void lookup(id); };

    return (
        <div className="max-w-xl mx-auto space-y-8">
            <div className="text-center space-y-4 pt-4 sm:pt-6">
                <h1 className="text-4xl md:text-5xl font-bold text-gradient">{t('find_title')}</h1>
                <p className="text-lg text-white/60">{t('find_intro')}</p>
            </div>
            <Card>
                <form onSubmit={onSubmit} noValidate className="space-y-4">
                    <Input
                        ref={inputRef}
                        id="find-id"
                        label={t('find_label')}
                        helperText={t('find_hint')}
                        value={id}
                        maxLength={64}
                        autoComplete="off"
                        spellCheck={false}
                        onChange={(e) => setId(e.target.value)}
                        error={fieldError || undefined}
                        leftIcon={<Search className="w-5 h-5" />}
                    />
                    <Button type="submit" className="w-full" isLoading={busy}>{t('find_button')}</Button>
                </form>
            </Card>
            {last && (
                <div ref={resultRef} tabIndex={-1} className="focus:outline-none">
                    {last.kind === 'found' ? (
                        <Card>
                            <p className="font-mono text-white text-lg">{last.data.service_request_id}</p>
                            <p className="text-white/70 mt-2 flex items-center gap-2">
                                <Swatch color={last.data.member.color} />
                                {t('find_found', { town: last.data.member.display_name })}
                            </p>
                            {/^https?:\/\//.test(last.data.track_url) && (
                                <a href={last.data.track_url} target="_blank" rel="noopener noreferrer"
                                    className="btn-outline btn-outline-md mt-4 w-full justify-center">
                                    <ExternalLink className="w-5 h-5" aria-hidden="true" />
                                    <span>{t('find_open', { town: last.data.member.display_name })}</span>
                                </a>
                            )}
                        </Card>
                    ) : (
                        <div className={`p-4 rounded-xl border ${last.kind === 'missing'
                            ? 'bg-amber-500/15 border-amber-500/30 text-amber-100'
                            : 'bg-red-500/20 border-red-500/30 text-red-200'}`}>
                            {last.kind === 'missing' ? t('find_missing') : last.message}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}
