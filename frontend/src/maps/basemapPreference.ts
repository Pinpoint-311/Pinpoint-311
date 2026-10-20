import type { BaseMapType } from './types';

/**
 * The map type a person last chose (satellite, roadmap...), shared by the staff
 * map and the Statistics maps so they open the same way. Satellite with labels
 * until someone picks otherwise. Kept in this browser only; a blocked or
 * corrupted store simply means the default.
 */
const KEY = 'pinpoint311.map.basemap';
export const DEFAULT_BASEMAP: BaseMapType = 'hybrid';
const ALLOWED: BaseMapType[] = ['roadmap', 'satellite', 'hybrid', 'terrain'];

export function preferredBaseMap(): BaseMapType {
    try {
        const v = localStorage.getItem(KEY) as BaseMapType | null;
        return v && ALLOWED.includes(v) ? v : DEFAULT_BASEMAP;
    } catch {
        return DEFAULT_BASEMAP;
    }
}

export function rememberBaseMap(type: BaseMapType | undefined | null): void {
    if (!type || !ALLOWED.includes(type)) return;
    try { localStorage.setItem(KEY, type); } catch { /* not remembered */ }
}
