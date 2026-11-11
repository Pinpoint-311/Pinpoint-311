/**
 * The county hub's own API (hub/app/main.py). Everything the front door shows
 * comes from here; the shared portal components make their few Pinpoint calls
 * (map settings, address search, photo check) themselves, and the hub relays
 * exactly those to one member.
 */

export interface Member {
    id: string;
    display_name: string;
    color: string;
    public_url: string;
    phone: string | null;
    is_county: boolean;
    municipality?: string | null;
}

export interface NonMember {
    display_name: string;
    phone?: string | null;
    website?: string | null;
    tool_name?: string | null;
    tool_url?: string | null;
    email?: string | null;
    note?: string | null;
}

export interface Agency {
    id?: string;
    name: string;
    phone?: string | null;
    url?: string | null;
    note?: string | null;
}

export interface HubConfig {
    county: {
        name: string;
        short_name: string;
        bbox: [number, number, number, number];
        center: [number, number];
        zoom: number;
        demo_banner: string | null;
        languages: string[];
    };
    members: Member[];
    strings: Record<string, Record<string, string>>;
    overview_days: number;
    limits: { description_min: number; description_max: number; photos_max: number; photo_bytes_max: number };
}

export interface Road { name: string | null; owner_code: string | null; distance_m: number }

export interface Resolved {
    status: 'member' | 'non_member' | 'outside';
    municipality: string | null;
    road: Road | null;
    member?: Member;
    non_member?: NonMember;
    road_offer?: (Member & { road_categories: string[]; road_name: string | null }) | null;
}

export interface Attribute {
    code: string;
    datatype: 'string' | 'text' | 'number' | 'datetime' | 'singlevaluelist' | 'multivaluelist';
    required: boolean;
    placeholder: string;
    label: string;
    values: { key: string; name: string }[];
}

export interface Service {
    service_code: string;
    service_name: string;
    description: string | null;
    icon?: string | null;
    attributes: Attribute[];
    location_mode?: string | null;
}

export type Route =
    | { action: 'file'; member: Member; service_code: string; service: Service; changed: boolean; reason: string; road: Road | null }
    | { action: 'agency'; agency: Agency; reason: string; road: Road | null };

export interface Contact { name?: string | null; phone?: string | null; email?: string | null; url?: string | null }

/** What POST /api/submit answers, whatever the status. */
export interface SubmitResult {
    outcome: 'filed' | 'redirected' | 'agency' | 'route_changed' | 'invalid' | 'rejected' | 'error' | 'busy' | 'unavailable';
    service_request_id?: string;
    track_url?: string;
    notice?: string | null;
    member?: Member;
    message?: string | null;
    jurisdiction?: string | null;
    road?: Road | string | null;
    contacts?: Contact[];
    agency?: Agency;
    route?: Route;
    messages?: string[];
    fields?: { field: string; message: string }[];
    maybe_filed?: boolean;
}

export interface OverviewRequest {
    id: string;
    member: string;
    service_name: string;
    status: 'open' | 'in_progress' | 'closed';
    requested: string | null;
    lat: number | null;
    long: number | null;
    address: string | null;
    url: string;
}

export interface Overview {
    from: string;
    to: string | null;
    members: (Member & { state: 'ok' | 'not_shared' | 'unavailable' | 'misconfigured'; count: number; truncated: boolean })[];
    categories: string[];
    counts: { total: number; by_status: Record<string, number> };
    requests: OverviewRequest[];
}

export class HubError extends Error {
    constructor(public status: number, public body: Record<string, unknown> & Partial<SubmitResult> & { retry_after?: number }) {
        super(String(body?.message || `HTTP ${status}`));
    }
}

export async function hubApi<T>(path: string, { method = 'GET', body, params }: {
    method?: string; body?: unknown; params?: Record<string, string | number | null | undefined>;
} = {}): Promise<T> {
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(params || {})) if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    const url = qs.toString() ? `${path}?${qs}` : path;
    let resp: Response;
    try {
        resp = await fetch(url, {
            method,
            headers: body ? { 'Content-Type': 'application/json', Accept: 'application/json' } : { Accept: 'application/json' },
            body: body ? JSON.stringify(body) : undefined,
            credentials: 'same-origin',
        });
    } catch {
        throw new HubError(0, { error: 'network' });
    }
    let data: unknown = null;
    try { data = await resp.json(); } catch { data = null; }
    if (!resp.ok) throw new HubError(resp.status, (data && typeof data === 'object' ? data : {}) as HubError['body']);
    return data as T;
}
