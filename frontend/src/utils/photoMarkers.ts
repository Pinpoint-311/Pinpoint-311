export interface PhotoMarker {
    marker?: string;
    source?: string;
    tool?: string | null;
    photo?: number | null;
}

/**
 * The AI markers the server read off the uploads
 * (backend/app/services/photo_provenance.py), kept on the "submitted" audit
 * entry. `photo` is the 1-based position in media_urls.
 */
export function photoMarkers(extra: unknown): PhotoMarker[] {
    const list = extra && typeof extra === 'object'
        ? (extra as { photo_ai_markers?: unknown }).photo_ai_markers
        : null;
    if (!Array.isArray(list)) return [];
    return list.filter((m): m is PhotoMarker => !!m && typeof m === 'object');
}

/**
 * What the file itself says, as a headline and its source:
 * { headline: "Possibly AI-generated", detail: "Content Credentials: made with ChatGPT" }.
 * A photo without a marker gets nothing, which says nothing about whether it
 * is real.
 */
export function photoMarkerText(m: PhotoMarker): { headline: string; detail: string } {
    const headline = m.marker === 'generated' ? 'Possibly AI-generated' : 'Possibly AI-altered';
    const where = m.source === 'c2pa' ? 'Content Credentials' : 'Photo metadata';
    const tool = typeof m.tool === 'string' ? m.tool.trim() : '';
    return { headline, detail: tool ? `${where}: made with ${tool}` : `Marked in ${where.toLowerCase()}` };
}
