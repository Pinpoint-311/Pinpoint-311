import type { RawMapsConfig } from '../maps';
import { HubError, type HubConfig } from './hubApi';
import type { Translate } from './strings';

/** What every front-door view is handed. */
export interface PageProps {
    config: HubConfig;
    t: Translate;
    lang: string;
    /** The front-door member's map settings (relayed /api/gis/config); null when unavailable. */
    maps: RawMapsConfig | null;
}

/** A town's colour, as the hub config gives it. */
export function Swatch({ color }: { color?: string | null }) {
    return (
        <span
            aria-hidden="true"
            className="inline-block w-3 h-3 rounded-full shrink-0 border border-white/40"
            style={{ background: color || '#6366f1' }}
        />
    );
}

/** What went wrong with a hub call, in the resident's words. */
export function errorText(err: unknown, t: Translate): string {
    if (err instanceof HubError) {
        if (err.status === 0) return t('error_network');
        if (err.status === 429) return t('error_rate', { seconds: err.body.retry_after ?? 60 });
        if (typeof err.body.message === 'string' && err.body.message) return err.body.message;
    }
    return t('error_generic');
}
