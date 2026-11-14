import { useState } from 'react';
import { languageLabel } from '../utils/languages';
import { sourceLabel } from '../utils/requestSource';
import { humanize } from '../utils/humanize';
import { ServiceRequestDetail, AuditLogEntry, RequestComment } from '../types';
import { Printer } from 'lucide-react';
import { MapProviderConfig, mapSnapshot } from '../maps';
import { qrSvg } from '../utils/qr';
import { isPlaceholderEmail } from '../utils/placeholderEmail';
import { analyzedByLabel } from '../utils/analyzedBy';
import { useAnnounce } from '../context/AccessibilityContext';

interface PrintWorkOrderProps {
    request: ServiceRequestDetail;
    auditLog?: AuditLogEntry[];
    comments?: RequestComment[];
    townshipName?: string;
    logoUrl?: string;
    /**
     * The town's chosen provider. Was a bare Google key, and the location panel
     * was a hardcoded Google Maps Embed iframe -- so a town on any other
     * provider printed a work order with an empty rectangle on it.
     */
    config?: MapProviderConfig;
}

const POPUP_BLOCKED =
    "The work order didn't open because your browser blocked the print window. Allow pop-ups for this site and try again.";

/** HTML-escape one value for the print page. */
export function escapeHtml(value: unknown): string {
    return String(value ?? '').replace(/[&<>"'`]/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;', '`': '&#96;',
    }[c] as string));
}

/** Escape every string (and object key) in a value, recursively. */
function escapeDeep<T>(value: T): T {
    if (typeof value === 'string') return escapeHtml(value) as unknown as T;
    if (Array.isArray(value)) return value.map(escapeDeep) as unknown as T;
    if (value && typeof value === 'object') {
        return Object.fromEntries(
            Object.entries(value as Record<string, unknown>).map(([k, v]) => [escapeHtml(k), escapeDeep(v)]),
        ) as T;
    }
    return value;
}

/** How long an embedded (iframe) map gets to draw its tiles before the print
 *  dialog opens. Exported for the test. */
export const MAP_EMBED_SETTLE_MS = 2000;

/** Only web and inline-image addresses may appear in an <img src>. */
function safeImageUrl(url: unknown): string | null {
    const u = String(url ?? '').trim();
    return /^(https?:\/\/|data:image\/(png|jpe?g|gif|webp);base64,|\/)/i.test(u) ? u : null;
}

export default function PrintWorkOrder({
    request: rawRequest, auditLog: rawAuditLog, comments: rawComments,
    townshipName: rawTownshipName, logoUrl: rawLogoUrl, config,
}: PrintWorkOrderProps) {
    const announce = useAnnounce();
    const [blocked, setBlocked] = useState(false);

    const handlePrint = () => {
        /* The print page is assembled as an HTML string and written into a
         * same-origin window, so every value in it must be escaped: a
         * resident's description, a public comment, a custom-question answer,
         * or an asset property containing markup would otherwise run as script
         * in a signed-in staff session when the work order is printed. Escaped
         * here, once, at the source -- every interpolation below reads these
         * copies -- so a new field added to the template later is safe by
         * default. Markup the code itself builds (icons, QR codes, the map
         * snapshot) is not user data and is not escaped. */
        const request = escapeDeep({
            ...rawRequest,
            media_urls: (rawRequest.media_urls || []).map(safeImageUrl).filter((u): u is string => !!u),
            completion_photo_url: safeImageUrl(rawRequest.completion_photo_url) ?? null,
        }) as typeof rawRequest;
        const auditLog = escapeDeep(rawAuditLog);
        const comments = escapeDeep(rawComments);
        const townshipName = rawTownshipName ? escapeHtml(rawTownshipName) : rawTownshipName;
        const safeLogo = safeImageUrl(rawLogoUrl);
        const logoUrl = safeLogo ? escapeHtml(safeLogo) : undefined;

        // Create a new window for printing
        const printWindow = window.open('', '_blank', 'width=800,height=600');
        /* A blocked pop-up used to return here in silence: the button did
         * nothing, said nothing, and looked identical to a button that had
         * worked, so the only clue was the browser's own blocked-pop-up
         * indicator — which a screen reader user never meets. Nothing else in
         * this component can fail visibly, so this is the one message it owes
         * the operator. */
        if (!printWindow) {
            setBlocked(true);
            announce(POPUP_BLOCKED, 'assertive');
            return;
        }
        setBlocked(false);

        // A flat image from whichever provider the town uses, or null when it
        // cannot supply one -- Apple signs its snapshots server-side, and no
        // provider is obliged to offer this. Null prints the address and
        // coordinates instead, which is what a crew in a van needs anyway.
        // Drawn here rather than fetched from api.qrserver.com, which used to
        // receive the report's coordinates in a URL on every print.
        const staffUrl = `${window.location.origin}/staff#${
            request.status === 'open' ? 'active'
            : request.status === 'in_progress' ? 'in_progress'
            : 'resolved'}/request/${request.service_request_id}`;
        const staffQr = qrSvg(staffUrl, { badge: 'record' });
        const mapQr = request.lat && request.long
            ? qrSvg(`https://www.google.com/maps?q=${request.lat},${request.long}`, { badge: 'location' })
            : null;

        const snapshot = request.lat && request.long
            ? mapSnapshot(config, { lat: request.lat, lng: request.long, zoom: 17, height: 300 })
            : null;

        const ai = request.ai_analysis as Record<string, any> | null;
        const priorityScore = request.manual_priority_score ?? ai?.priority_score ?? 5;
        const matchedAsset = (request as any).matched_asset;

        // Format date helper
        const formatDate = (dateStr: string | null) => {
            if (!dateStr) return 'N/A';
            return new Date(dateStr).toLocaleString();
        };

        // Priority label
        const getPriorityLabel = (score: number) => {
            if (score >= 9) return { label: 'CRITICAL', color: '#dc2626' };
            if (score >= 7) return { label: 'HIGH', color: '#ea580c' };
            if (score >= 4) return { label: 'MEDIUM', color: '#ca8a04' };
            return { label: 'LOW', color: '#16a34a' };
        };
        const priority = getPriorityLabel(priorityScore);

        // Determine if priority is AI suggested or staff confirmed
        const isManualPriority = request.manual_priority_score !== null && request.manual_priority_score !== undefined;
        const prioritySource = isManualPriority ? 'Staff Confirmed' : (ai?.priority_score ? 'AI Suggested' : 'Default');

        // Status label
        const getStatusLabel = (status: string, substatus: string | null) => {
            if (status === 'closed') {
                if (substatus === 'resolved') return 'RESOLVED';
                if (substatus === 'no_action') return 'NO ACTION NEEDED';
                if (substatus === 'third_party') return 'REFERRED';
                return 'CLOSED';
            }
            return status.toUpperCase().replace('_', ' ');
        };

        // Source label
        // Same labels as the staff view and the intake "Received by" selector.
        const getSourceLabel = (source: string) => escapeHtml(sourceLabel(source));

        // SVG Icons for formal look
        const icons = {
            history: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>`,
            location: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>`,
            document: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/></svg>`,
            camera: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>`,
            brain: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9.5 2A2.5 2.5 0 0 1 12 4.5v15a2.5 2.5 0 0 1-4.96.44 2.5 2.5 0 0 1-2.96-3.08 3 3 0 0 1-.34-5.58 2.5 2.5 0 0 1 1.32-4.24 2.5 2.5 0 0 1 4.44-1.54"/><path d="M14.5 2A2.5 2.5 0 0 0 12 4.5v15a2.5 2.5 0 0 0 4.96.44 2.5 2.5 0 0 0 2.96-3.08 3 3 0 0 0 .34-5.58 2.5 2.5 0 0 0-1.32-4.24 2.5 2.5 0 0 0-4.44-1.54"/></svg>`,
            link: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`,
            list: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/></svg>`,
            user: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`,
            check: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`,
            clipboard: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/></svg>`,
            alert: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`,
            notes: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>`,
            comment: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
            flag: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>`,
        };

        // Build photos HTML
        const photosHtml = request.media_urls?.length ? `
            <div class="section">
                <h3>${icons.camera} Photos (${request.media_urls.length})</h3>
                <div class="photos">
                    ${request.media_urls.map((url, i) =>
                        /* Every photo carried the identical alt text, so a
                           read-aloud or a text extraction of this sheet said
                           "Issue photo" three times with nothing to tell the
                           three apart. Numbering them at least says which one
                           is being referred to. */
                        `<img src="${url}" alt="Photo ${i + 1} of ${request.media_urls!.length} submitted with request ${request.service_request_id}" />`
                    ).join('')}
                </div>
            </div>
        ` : '';

        // Build completion photo HTML
        const completionHtml = request.status === 'closed' && (request.completion_message || request.completion_photo_url) ? `
            <div class="section completion">
                <h3>${icons.check} Resolution</h3>
                ${request.completion_message ? `<p><strong>Message:</strong> ${request.completion_message}</p>` : ''}
                ${request.completion_photo_url ? `<img src="${request.completion_photo_url}" alt="Completion photo" style="max-height: 150px;" />` : ''}
            </div>
        ` : '';

        // Build AI analysis HTML - use correct field names with improved tag styling
        const qualitativeText = ai?.qualitative_analysis ?? request.ai_summary ?? null;
        const safetyFlagsHtml = ai?.safety_flags?.length ? `
            <div class="ai-tags safety-tags">
                <strong>Safety Flags:</strong>
                ${ai.safety_flags.map((flag: string) => `<span class="tag tag-danger">${humanize(flag)}</span>`).join('')}
            </div>
        ` : '';

        // Earlier reports at or near this spot: the list the system matched
        // (the dashboard's similar reports). Facts only -- date, what was
        // reported, how far away. The AI's "Historical Trend" sentence is an
        // interpretation and stays on screen, off the crew's sheet. Location,
        // never the person: nothing here says who filed what.
        const analyzedBy = analyzedByLabel(ai?.analyzed_by);
        // "Sep 3, 2026" from the date a request ID carries (REQ-YYYYMMDD-...),
        // and "40 m away" from the match reason ("Within 40m • ...").
        const idDate = (id: string) => {
            const m = /^REQ-(\d{4})(\d{2})(\d{2})-/.exec(id || '');
            return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }) : '';
        };
        const distance = (why: string) => {
            const m = /Within\s+(\d+)\s*m\b/i.exec(why || '');
            return m ? `${m[1]} m away` : '';
        };
        const earlier: { id?: string; description?: string; justification?: string }[] = ai?.similar_reports || [];
        const historyHtml = earlier.length ? `
            <div class="section history-section">
                <h3>${icons.history} History at this location
                    <span class="history-count">${earlier.length} earlier ${earlier.length === 1 ? 'report' : 'reports'}</span>
                </h3>
                ${earlier.map(r => `
                    <div class="history-row">
                        <span class="history-date">${idDate(r.id || '') || '—'}</span>
                        <span class="history-what">
                            <span class="history-desc">${r.description || ''}</span>
                            <span class="history-id">${r.id || ''}</span>
                        </span>
                        <span class="history-dist">${distance(r.justification || '')}</span>
                    </div>
                `).join('')}
            </div>
        ` : '';
        const aiHtml = (ai || qualitativeText) && !ai?.error && !ai?._error ? `
            <div class="section ai-analysis">
                <h3>${icons.brain} AI Analysis</h3>
                ${qualitativeText ? `<p><strong>Summary:</strong> ${qualitativeText}</p>` : ''}
                ${analyzedBy ? `<p class="analyzed-by">Analyzed by ${analyzedBy}${request.ai_analyzed_at ? ` · ${formatDate(request.ai_analyzed_at)}` : ''}</p>` : ''}
                ${ai?.classification || request.ai_classification ? `
                    <div class="ai-tags">
                        <strong>Classification:</strong>
                        <span class="tag tag-purple">${humanize(ai?.classification || request.ai_classification)}</span>
                    </div>
                ` : ''}
                ${ai?.root_cause ? `<p><strong>Root Cause:</strong> ${ai.root_cause}</p>` : ''}
                ${ai?.recommended_action ? `<p><strong>Recommended Action:</strong> ${ai.recommended_action}</p>` : ''}
                ${safetyFlagsHtml}
            </div>
        ` : '';

        // Build matched asset HTML with all properties
        const formatPropertyLabel = (key: string) => {
            return key
                .replace(/_/g, ' ')
                .replace(/([a-z])([A-Z])/g, '$1 $2')
                .split(' ')
                .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
                .join(' ');
        };

        const getAssetPropertiesHtml = () => {
            if (!matchedAsset?.properties) return '';
            const entries = Object.entries(matchedAsset.properties)
                .filter(([key, value]) => {
                    // Exclude common ID fields
                    if (['id', 'asset_id', 'name', 'layer_name', 'objectid', 'fid', 'gid', 'shape', 'geometry'].includes(key.toLowerCase())) return false;
                    // Exclude null/undefined/empty
                    if (value === null || value === undefined || value === '') return false;
                    return true;
                });
            if (entries.length === 0) return '';
            return `
                <div class="asset-properties">
                    <strong>Properties:</strong>
                    <div class="grid asset-grid">
                        ${entries.map(([key, value]) => `
                            <div><span class="prop-label">${formatPropertyLabel(key)}:</span> ${String(value)}</div>
                        `).join('')}
                    </div>
                </div>
            `;
        };

        const assetHtml = matchedAsset ? `
            <div class="section asset">
                <h3>${icons.link} Matched Asset</h3>
                <div class="asset-header">
                    <div><strong>Layer:</strong> ${matchedAsset.layer_name}</div>
                    ${matchedAsset.asset_id ? `<div><strong>Asset ID:</strong> <span class="mono">${matchedAsset.asset_id}</span></div>` : ''}
                    ${matchedAsset.asset_type ? `<div><strong>Type:</strong> ${matchedAsset.asset_type}</div>` : ''}
                    ${matchedAsset.distance_meters !== undefined ? `<div><strong>Distance:</strong> ${matchedAsset.distance_meters < 1 ? 'On location' : Math.round(matchedAsset.distance_meters) + 'm away'}</div>` : ''}
                </div>
                ${getAssetPropertiesHtml()}
            </div>
        ` : '';

        // Location context: the parcel / zone the report fell in, as recorded
        // at intake with the layer's staff allowlist only. Already escaped by
        // escapeDeep above (keys and values), so interpolated as-is.
        const gisContext = (((request as any).gis_context || []) as Array<{
            layer_name?: string; label?: string; feature_key?: string; properties?: Record<string, unknown>;
        }>).filter(e => e && typeof e === 'object');
        const contextValue = (v: unknown) => (v !== null && typeof v === 'object' ? JSON.stringify(v) : String(v));
        const contextHtml = gisContext.length ? `
            <div class="section asset context">
                <h3>${icons.location} Location Context</h3>
                ${gisContext.map(e => {
                    const props = Object.entries(e.properties || {})
                        .filter(([, v]) => v !== null && v !== undefined && v !== '');
                    return `
                    <div class="context-entry">
                        <div class="asset-header">
                            <div><strong>Layer:</strong> ${e.layer_name || ''}</div>
                            <div><strong>${e.label && e.label !== e.feature_key ? 'Feature' : 'ID'}:</strong> ${e.label || e.feature_key || ''}</div>
                        </div>
                        ${props.length ? `
                        <div class="grid asset-grid">
                            ${props.map(([k, v]) => `<div><span class="prop-label">${formatPropertyLabel(k)}:</span> ${contextValue(v)}</div>`).join('')}
                        </div>` : ''}
                    </div>`;
                }).join('')}
            </div>
        ` : '';

        // Build timeline HTML
        const timelineHtml = auditLog?.length ? `
            <div class="section timeline">
                <h3>${icons.list} Timeline</h3>
                <table>
                    <tr><th>Date</th><th>Action</th><th>By</th><th>Details</th></tr>
                    ${auditLog.map(entry => `
                        <tr>
                            <td>${formatDate(entry.created_at)}</td>
                            <td>${humanize(entry.action)}</td>
                            <td>${entry.actor_name || humanize(entry.actor_type)}</td>
                            <td>${entry.new_value || ''}</td>
                        </tr>
                    `).join('')}
                </table>
            </div>
        ` : '';

        // Build custom fields HTML - format labels nicely
        const formatFieldLabel = (key: string) => {
            return key
                .replace(/_/g, ' ')
                .replace(/([a-z])([A-Z])/g, '$1 $2')
                .split(' ')
                .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
                .join(' ');
        };

        const customFieldsHtml = request.custom_fields && Object.keys(request.custom_fields).length ? `
            <div class="section custom-fields">
                <h3>${icons.clipboard} Additional Information</h3>
                <div class="grid">
                    ${Object.entries(request.custom_fields).map(([key, value]) => `
                        <div><strong>${formatFieldLabel(key)}:</strong> ${Array.isArray(value) ? value.join(', ') : value}</div>
                    `).join('')}
                </div>
            </div>
        ` : '';


        // Everything said about this report, in the order it was said.
        //
        // Two problems, one fix. Only internal notes printed, which reads as a
        // privacy decision and is the opposite of one: the resident's own
        // words are the field notes -- "it's the second driveway", "the smell
        // comes back after rain" -- and a crew standing in the street had
        // every staff comment and none of them.
        //
        // And splitting them into two blocks lost the thing that makes them
        // readable. "Is this the one by the school?" in one list and "yes, the
        // second driveway" in another is a conversation with the replies filed
        // separately from the questions. Interleaved, it reads as what it is.
        //
        // Internal notes stay marked, because the difference matters when the
        // sheet is read aloud to a resident at the door.
        // A note taken at intake before notes became comments still lives in
        // staff_notes. It reads as what it was: the first internal note, by
        // whoever logged the request, at the time it was logged.
        const intakeNote = request.staff_notes ? [{
            id: -1,
            username: auditLog?.find(e => e.action === 'submitted' && e.actor_type === 'staff')?.actor_name || 'Staff',
            content: request.staff_notes,
            visibility: 'internal',
            created_at: request.requested_datetime,
        }] : [];
        const conversation = [...intakeNote, ...(comments || [])].sort((a, b) => {
            const at = a.created_at ? Date.parse(a.created_at) : 0;
            const bt = b.created_at ? Date.parse(b.created_at) : 0;
            return at - bt;
        });

        const commentsHtml = conversation.length ? `
            <div class="section comments-section">
                <h3>${icons.comment} Conversation (${conversation.length})</h3>
                <div class="comments-list">
                    ${conversation.map(c => {
                        // Every entry says what it is in words, so the sheet
                        // reads the same photocopied in black and white.
                        const kind = c.visibility === 'internal' ? 'internal'
                            : c.username === 'Resident' ? 'resident' : 'public';
                        const tag = { internal: 'Internal note', public: 'Public reply', resident: 'From resident' }[kind];
                        return `
                        <div class="comment-item comment-${kind}">
                            <div class="comment-header">
                                <span class="comment-who"><strong>${c.username}</strong><span class="comment-tag comment-tag-${kind}">${tag}</span></span>
                                <span class="comment-date">${formatDate(c.created_at)}</span>
                            </div>
                            <div class="comment-body">${c.content.replace(/\n/g, '<br/>')}</div>
                        </div>`;
                    }).join('')}
                </div>
            </div>
        ` : '';

        // Legal hold banner, from `legal_hold` -- the field retention honors.
        // It used to read the content-screen `flagged` and print the
        // moderation reason as the hold reason, so any report with mild
        // profanity printed as "under legal hold". The content flag is an
        // internal moderation note and does not belong on a crew's sheet.
        const legalHoldHtml = (request as any).legal_hold ? `
            <div class="legal-hold-banner">
                ${icons.flag} <strong>LEGAL HOLD</strong> — This record is under legal hold and exempt from the retention policy.
            </div>
        ` : '';

        const html = `
            <!DOCTYPE html>
            <!-- WCAG 3.1.1: the generated document is its own page, so it needs
                 its own language. Without it a screen reader reads a work order
                 in whatever voice it happened to be left in. The sheet's own
                 wording is the staff console's language, not the resident's
                 preferred one — that governs the correspondence, not this. -->
            <html lang="${document.documentElement.lang || 'en'}">
            <head>
                <title>Work Order - ${request.service_request_id}</title>
                <style>
                    * { margin: 0; padding: 0; box-sizing: border-box; }
                    body { 
                        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                        font-size: 11px;
                        line-height: 1.4;
                        color: #1f2937;
                        padding: 20px;
                    }
                    .header {
                        display: flex;
                        justify-content: space-between;
                        align-items: flex-start;
                        border-bottom: 3px solid #1e40af;
                        padding-bottom: 15px;
                        margin-bottom: 15px;
                    }
                    .header-left {
                        display: flex;
                        align-items: center;
                        gap: 12px;
                    }
                    .header-left img {
                        max-height: 50px;
                        max-width: 100px;
                    }
                    .header-left h1 {
                        font-size: 20px;
                        color: #1e40af;
                    }
                    .header-left p {
                        color: #6b7280;
                        font-size: 10px;
                    }
                    .header-right {
                        text-align: right;
                    }
                    .request-id {
                        font-size: 18px;
                        font-weight: bold;
                        font-family: monospace;
                        color: #1f2937;
                    }
                    .status-badge {
                        display: inline-block;
                        padding: 4px 12px;
                        border-radius: 4px;
                        font-weight: bold;
                        font-size: 10px;
                        margin-top: 5px;
                    }
                    .status-open { background: #fef3c7; color: #92400e; }
                    .status-in_progress { background: #dbeafe; color: #1e40af; }
                    .status-closed { background: #d1fae5; color: #065f46; }
                    .priority-badge {
                        display: inline-block;
                        padding: 4px 12px;
                        border-radius: 4px;
                        font-weight: bold;
                        font-size: 10px;
                        margin-left: 5px;
                        color: white;
                    }
                    .legal-hold-banner {
                        background: #fef3c7;
                        border: 2px solid #f59e0b;
                        border-radius: 6px;
                        padding: 8px 14px;
                        margin-bottom: 15px;
                        font-size: 11px;
                        font-weight: 600;
                        color: #92400e;
                        display: flex;
                        align-items: center;
                        gap: 8px;
                    }
                    .meta-grid {
                        display: grid;
                        grid-template-columns: repeat(3, 1fr);
                        gap: 8px;
                        margin-bottom: 15px;
                        background: #f9fafb;
                        padding: 12px;
                        border-radius: 6px;
                        border: 1px solid #e5e7eb;
                    }
                    .meta-item label {
                        display: block;
                        font-size: 9px;
                        color: #6b7280;
                        text-transform: uppercase;
                        margin-bottom: 2px;
                        letter-spacing: 0.5px;
                    }
                    .meta-item span {
                        font-weight: 600;
                    }
                    .section {
                        margin-bottom: 12px;
                        page-break-inside: avoid;
                    }
                    .section h3 {
                        font-size: 12px;
                        color: #374151;
                        border-bottom: 1px solid #e5e7eb;
                        padding-bottom: 5px;
                        margin-bottom: 8px;
                        display: flex;
                        align-items: center;
                        gap: 6px;
                    }
                    .section h3 svg {
                        flex-shrink: 0;
                    }
                    .description {
                        background: #f3f4f6;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #1e40af;
                    }
                    .photos {
                        display: flex;
                        gap: 10px;
                        flex-wrap: wrap;
                    }
                    .photos img {
                        max-height: 120px;
                        max-width: 200px;
                        border-radius: 4px;
                        border: 1px solid #e5e7eb;
                    }
                    .grid {
                        display: grid;
                        grid-template-columns: repeat(2, 1fr);
                        gap: 5px 15px;
                    }
                    .ai-analysis {
                        background: #f5f3ff;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #7c3aed;
                    }
                    .ai-analysis p { margin-bottom: 5px; }
                    .ai-tags {
                        margin-bottom: 8px;
                        display: flex;
                        align-items: center;
                        flex-wrap: wrap;
                        gap: 6px;
                    }
                    .ai-tags strong {
                        margin-right: 4px;
                    }
                    .tag {
                        display: inline-block;
                        padding: 2px 8px;
                        border-radius: 4px;
                        font-size: 10px;
                        font-weight: 500;
                    }
                    .tag-purple {
                        background: #ede9fe;
                        color: #6d28d9;
                        border: 1px solid #c4b5fd;
                    }
                    .tag-gray {
                        background: #f3f4f6;
                        color: #374151;
                        border: 1px solid #d1d5db;
                    }
                    .tag-danger {
                        background: #fef2f2;
                        color: #dc2626;
                        border: 1px solid #fecaca;
                    }
                    .priority-source {
                        font-size: 9px;
                        color: #6b7280;
                        font-weight: normal;
                        margin-left: 3px;
                    }
                    .asset {
                        background: #ecfdf5;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #10b981;
                    }
                    .asset.context {
                        background: #fffbeb;
                        border-left-color: #f59e0b;
                    }
                    .context-entry + .context-entry {
                        border-top: 1px solid rgba(245, 158, 11, 0.3);
                        margin-top: 8px;
                        padding-top: 8px;
                    }
                    .asset-header {
                        display: grid;
                        grid-template-columns: repeat(2, 1fr);
                        gap: 5px 15px;
                        margin-bottom: 8px;
                    }
                    .asset-properties {
                        border-top: 1px solid rgba(16, 185, 129, 0.3);
                        padding-top: 8px;
                        margin-top: 8px;
                    }
                    .asset-grid {
                        margin-top: 5px;
                    }
                    .prop-label {
                        color: #6b7280;
                    }
                    .mono {
                        font-family: monospace;
                        background: #d1fae5;
                        padding: 1px 4px;
                        border-radius: 3px;
                    }
                    .location-container {
                        display: flex;
                        justify-content: space-between;
                        align-items: flex-start;
                        gap: 15px;
                    }
                    .location-info {
                        flex: 1;
                    }
                    .qr-codes {
                        display: flex;
                        gap: 12px;
                    }
                    .qr-item {
                        display: flex;
                        flex-direction: column;
                        align-items: center;
                        text-align: center;
                    }
                    /* svg as well as img: the codes are drawn inline now, and a
                       little larger so the glyph in the middle stays legible on
                       paper. Vector, so this costs no sharpness. */
                    .qr-item img,
                    .qr-item svg {
                        width: 96px;
                        height: 96px;
                        border: 1px solid #e5e7eb;
                        border-radius: 4px;
                    }
                    .qr-item span {
                        font-size: 8px;
                        color: #6b7280;
                        margin-top: 3px;
                    }
                    .map-embed iframe {
                        display: block;
                    }
                    @media print {
                        .qr-item img, .map-embed iframe {
                            -webkit-print-color-adjust: exact;
                            print-color-adjust: exact;
                        }
                    }
                    .custom-fields {
                        background: #fffbeb;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #f59e0b;
                    }
                    .completion {
                        background: #d1fae5;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #059669;
                    }
                    .completion img {
                        max-height: 150px;
                        margin-top: 8px;
                        border-radius: 4px;
                    }
                    .reporter {
                        background: #f0f9ff;
                        padding: 12px;
                        border-radius: 6px;
                        border-left: 4px solid #0284c7;
                    }
                    .analyzed-by { font-size: 10px; color: #6b7280; margin-top: 2px; }
                    .history-section { background: #f9fafb; padding: 12px; border-radius: 6px; border-left: 4px solid #64748b; }
                    .history-section h3 { display: flex; align-items: center; gap: 8px; }
                    .history-count { margin-left: auto; font-size: 10px; font-weight: 600; color: #374151; border: 1px solid #d1d5db; border-radius: 999px; padding: 1px 8px; }
                    .history-row { display: grid; grid-template-columns: 84px 1fr auto; column-gap: 12px; align-items: baseline; padding: 7px 0; border-top: 1px solid #e5e7eb; }
                    .history-section h3 + .history-row { border-top: none; }
                    .history-date { font-size: 11px; font-weight: 600; color: #111827; white-space: nowrap; }
                    .history-what { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
                    .history-desc { font-size: 12px; color: #111827; }
                    .history-id { font-family: ui-monospace, monospace; font-size: 9.5px; color: #6b7280; }
                    .history-dist { font-size: 11px; color: #374151; white-space: nowrap; }
                    .comment-who {
                        display: inline-flex;
                        align-items: center;
                        gap: 8px;
                        min-width: 0;
                    }
                    .comment-tag {
                        font-size: 9px;
                        font-weight: 600;
                        text-transform: uppercase;
                        letter-spacing: 0.05em;
                        border: 1px solid;
                        border-radius: 999px;
                        padding: 1px 7px;
                        white-space: nowrap;
                    }
                    .comment-internal { border-left: 4px solid #d97706; background: #fffbeb; }
                    .comment-public { border-left: 4px solid #059669; background: #ffffff; }
                    .comment-resident { border-left: 4px solid #2563eb; background: #eff6ff; }
                    .comment-tag-internal { color: #92400e; border-color: #f59e0b; background: #fef3c7; }
                    .comment-tag-public { color: #065f46; border-color: #10b981; background: #d1fae5; }
                    .comment-tag-resident { color: #1e40af; border-color: #60a5fa; background: #dbeafe; }
                    .legal-hold-reason {
                        margin-top: 6px;
                        font-weight: 400;
                        font-size: 11px;
                    }
                    .comments-section {
                        background: #f8fafc;
                        padding: 12px;
                        border-radius: 6px;
                        border: 1px solid #e5e7eb;
                    }
                    .comments-list {
                        display: flex;
                        flex-direction: column;
                        gap: 8px;
                    }
                    .comment-item {
                        padding: 8px 10px;
                        border-radius: 4px;
                        border-top: 1px solid #e5e7eb;
                        border-right: 1px solid #e5e7eb;
                        border-bottom: 1px solid #e5e7eb;
                        page-break-inside: avoid;
                    }
                    .comment-header {
                        display: flex;
                        justify-content: space-between;
                        align-items: center;
                        gap: 12px;
                        margin-bottom: 4px;
                        font-size: 11px;
                    }
                    .comment-date {
                        color: #6b7280;
                    }
                    .comment-body {
                        font-size: 12px;
                        line-height: 1.45;
                    }
                    table {
                        width: 100%;
                        border-collapse: collapse;
                        font-size: 10px;
                    }
                    th, td {
                        border: 1px solid #e5e7eb;
                        padding: 6px 8px;
                        text-align: left;
                    }
                    th {
                        background: #f3f4f6;
                        font-weight: 600;
                    }
                    .footer {
                        margin-top: 20px;
                        padding-top: 10px;
                        border-top: 1px solid #e5e7eb;
                        display: flex;
                        justify-content: space-between;
                        font-size: 9px;
                        color: #9ca3af;
                    }
                    .signature-box {
                        margin-top: 20px;
                        display: grid;
                        grid-template-columns: 1fr 1fr;
                        gap: 30px;
                    }
                    .signature-line {
                        border-top: 1px solid #374151;
                        padding-top: 5px;
                        font-size: 10px;
                        color: #6b7280;
                    }
                    .field-notes {
                        margin-top: 15px;
                        page-break-inside: avoid;
                    }
                    .field-notes h3 {
                        font-size: 12px;
                        color: #374151;
                        border-bottom: 1px solid #e5e7eb;
                        padding-bottom: 5px;
                        margin-bottom: 8px;
                        display: flex;
                        align-items: center;
                        gap: 6px;
                    }
                    .field-notes-lines {
                        border: 1px solid #e5e7eb;
                        border-radius: 6px;
                        padding: 8px;
                        min-height: 80px;
                        background: #fafafa;
                    }
                    .field-notes-lines .line {
                        border-bottom: 1px solid #e5e7eb;
                        height: 22px;
                    }
                    .field-notes-lines .line:last-child {
                        border-bottom: none;
                    }
                    @media print {
                        body { padding: 0; }
                        .section { page-break-inside: avoid; }
                    }
                </style>
            </head>
            <body>
                <div class="header">
                    <div class="header-left">
                        ${logoUrl ? `<img src="${logoUrl}" alt="Logo" />` : ''}
                        <div>
                            <h1>${townshipName || 'Municipal'} Work Order</h1>
                            <p>311 Service Request</p>
                        </div>
                    </div>
                    <div class="header-right">
                        <div class="request-id">#${request.service_request_id}</div>
                        <span class="status-badge status-${request.status}">${getStatusLabel(request.status, request.closed_substatus)}</span>
                        <span class="priority-badge" style="background: ${priority.color}">${priority.label} (${priorityScore}/10) <span class="priority-source">• ${prioritySource}</span></span>
                    </div>
                </div>

                ${legalHoldHtml}

                <div class="meta-grid">
                    <div class="meta-item">
                        <label>Category</label>
                        <span>${request.service_name}</span>
                    </div>
                    <div class="meta-item">
                        <label>Submitted</label>
                        <span>${formatDate(request.requested_datetime)}</span>
                    </div>
                    <div class="meta-item">
                        <label>Source</label>
                        <span>${getSourceLabel(request.source)}</span>
                    </div>
                    <div class="meta-item">
                        <label>Department</label>
                        <span>${request.assigned_department?.name || 'Unassigned'}</span>
                    </div>
                    <div class="meta-item">
                        <label>Assigned To</label>
                        <span>${request.assigned_to || 'Unassigned'}</span>
                    </div>
                    <div class="meta-item">
                        <label>Last Updated</label>
                        <span>${formatDate(request.updated_datetime)}</span>
                    </div>
                    <div class="field">
                        <label>Closed</label>
                        <span>${request.closed_datetime ? formatDate(request.closed_datetime) : '—'}</span>
                    </div>
                </div>

                <div class="section">
                    <h3>${icons.location} Location & Quick Access</h3>
                    <div class="location-container">
                        <div class="location-info">
                            <p><strong>${request.address || 'No address'}</strong></p>
                            ${request.lat && request.long ? `
                                <p style="color: #6b7280; font-size: 10px;">GPS: ${request.lat.toFixed(6)}, ${request.long.toFixed(6)}</p>
                            ` : ''}
                        </div>
                        <div class="qr-codes">
                            ${staffQr ? `
                                <div class="qr-item">
                                    ${staffQr}
                                    <span>Staff Portal</span>
                                </div>
                            ` : ''}
                            ${mapQr ? `
                                <div class="qr-item">
                                    ${mapQr}
                                    <span>Open in Maps</span>
                                </div>
                            ` : ''}
                        </div>
                    </div>
                    ${snapshot ? `
                        <div class="map-embed">
                            ${snapshot.kind === 'image' ? `
                                <img
                                    src="${snapshot.url}"
                                    alt="Aerial view of the reported location"
                                    style="width: 100%; height: 150px; object-fit: cover; border: 1px solid #e5e7eb; border-radius: 6px; margin-top: 10px;"
                                />
                            ` : `
                                <iframe
                                    src="${snapshot.url}"
                                    width="100%"
                                    height="150"
                                    style="border: 1px solid #e5e7eb; border-radius: 6px; margin-top: 10px;"
                                    referrerpolicy="no-referrer-when-downgrade"
                                ></iframe>
                            `}
                        </div>
                    ` : ''}
                </div>

                <div class="section">
                    <h3>${icons.document} Issue Description</h3>
                    <div class="description">${request.description}</div>
                </div>

                ${customFieldsHtml}
                ${assetHtml}
                ${contextHtml}
                ${photosHtml}
                ${aiHtml}
                ${historyHtml}
                                ${commentsHtml}
                ${completionHtml}

                <div class="section reporter">
                    <h3>${icons.user} Reporter Contact</h3>
                    <div class="grid">
                        <div><strong>Name:</strong> ${request.first_name || ''} ${request.last_name || ''}</div>
                        <div><strong>Email:</strong> ${isPlaceholderEmail(request.email) ? 'No email given' : request.email}</div>
                        ${request.phone ? `<div><strong>Phone:</strong> ${request.phone}</div>` : ''}
                        <div><strong>Preferred Language:</strong> ${escapeHtml(languageLabel((request as any).preferred_language))}</div>
                    </div>
                </div>

                ${timelineHtml}

                <div class="field-notes">
                    <h3>${icons.notes} Field Notes</h3>
                    <div class="field-notes-lines">
                        <div class="line"></div>
                        <div class="line"></div>
                        <div class="line"></div>
                        <div class="line"></div>
                    </div>
                </div>

                <div class="signature-box">
                    <div>
                        <div class="signature-line">Staff Signature / Date</div>
                    </div>
                    <div>
                        <div class="signature-line">Supervisor Approval / Date</div>
                    </div>
                </div>

                <div class="footer">
                    <span>Generated: ${new Date().toLocaleString()}</span>
                    <span>Powered by Pinpoint 311</span>
                </div>
            </body>
            </html>
        `;

        printWindow.document.write(html);
        printWindow.document.close();

        // The window's load event waits for the images and for the map frame
        // (which is why the frame is not lazy: a lazy frame does not hold it
        // up, and the dialog opened over a blank map). An embedded map then
        // still has to draw its tiles, which nothing outside the frame can
        // observe, so it gets a longer pause than a plain image does.
        const settleMs = snapshot?.kind === 'embed' ? MAP_EMBED_SETTLE_MS : 500;
        printWindow.onload = () => {
            setTimeout(() => {
                printWindow.print();
            }, settleMs);
        };
    };

    return (
        <div className="flex flex-col gap-2">
            <button
                type="button"
                onClick={handlePrint}
                aria-describedby={blocked ? 'print-work-order-error' : undefined}
                className="flex items-center gap-2 px-3 py-2 bg-slate-700 hover:bg-slate-600 text-white rounded-lg transition-colors text-sm"
                title="Print Work Order as PDF"
            >
                <Printer className="w-4 h-4" aria-hidden="true" />
                <span>Print Work Order</span>
            </button>
            {blocked && (
                /* Visible as well as announced: a sighted operator got no
                 * feedback either, and "nothing happened" is the hardest kind
                 * of failure to report to a helpdesk. Visible only, though —
                 * it used to carry role="alert" in the same commit that pushed
                 * the same sentence through announce(), and two assertive
                 * regions written together means a screen reader speaks
                 * neither, which put the operator back at a button that
                 * appeared to do nothing. The id stays: the button's
                 * aria-describedby points here. */
                <p
                    id="print-work-order-error"
                    className="max-w-xs text-xs text-amber-200 bg-amber-500/10 border border-amber-400/30 rounded-lg px-2.5 py-2"
                >
                    {POPUP_BLOCKED}
                </p>
            )}
        </div>
    );
}
