import type { Page } from '@playwright/test';

/** A made-up town with the longest real category names we have seen, so a
 *  layout that only survives short English labels fails here. */
const SERVICES = [
    ['NOISE', 'Noise Complaint', 'Volume2'], ['GRAFFITI', 'Graffiti', 'SprayCan'],
    ['POTHOLE', 'Pothole', 'Circle'], ['SIDEWALK', 'Sidewalk Issue', 'Footprints'],
    ['SIGN', 'Sign Problem', 'Signpost'], ['STREETLIGHT', 'Street Light', 'Lightbulb'],
    ['TRASH', 'Trash / Litter', 'Trash2'], ['WATER', 'Water and Sewer Collection (Non-Emergency)', 'Droplets'],
    ['TRAFFIC', 'Traffic Safety Concerns (Non-Emergency)', 'TrafficCone'], ['OTHER', 'Other Issue', 'HelpCircle'],
].map(([code, name, icon], i) => ({
    id: i + 1, service_code: code, service_name: name, icon, is_active: true, display_order: i,
    description: `Report ${name.toLowerCase()} issues anywhere in town`, routing_mode: 'township',
    routing_config: {}, location_mode: 'required',
}));

const REQUESTS = Array.from({ length: 12 }, (_, i) => ({
    service_request_id: `REQ-20261028-${String(1000 + i)}`, service_code: SERVICES[i % SERVICES.length].service_code,
    service_name: SERVICES[i % SERVICES.length].service_name, description: 'A sample report used by the layout tests.',
    status: ['open', 'in_progress', 'closed'][i % 3], address: `${10 + i} Example Road, Maple Ridge`,
    lat: 40.0 + i / 1000, long: -74.0 - i / 1000, requested_datetime: '2026-10-20T14:00:00Z', updated_datetime: '2026-10-21T14:00:00Z',
}));

const API: Record<string, unknown> = {
    '/api/system/settings': { township_name: 'Maple Ridge Township', logo_url: '', hero_text: 'How can we help?', primary_color: '#6366f1', modules: {} },
    '/api/system/config': { managed_mode: false, translation_enabled: false, public_origin: 'http://127.0.0.1:4317' },
    '/api/services/': SERVICES,
    '/api/map-layers/': [],
    '/api/gis/config': { has_google_maps: false, map_provider: null },
    '/api/open311/v2/public/requests': REQUESTS,
    '/api/system/translate/languages': { codes: ['en', 'es'] },
};

/** Answer every API call from the table above; anything else gets an empty
 *  object, so a new endpoint cannot make the test reach for a real server. */
export async function fakeApi(page: Page, { welcomed = true } = {}) {
    await page.route('**/api/**', route => {
        const path = new URL(route.request().url()).pathname;
        return route.fulfill({ json: API[path] ?? {} });
    });
    // Third-party map SDKs never load in this test.
    await page.route(/googleapis\.com|gstatic\.com|arcgis\.com|atlas\.microsoft\.com|apple-mapkit\.com/, r => r.abort());
    if (welcomed) await page.addInitScript(() => { try { localStorage.setItem('disclaimer_acknowledged_v1', 'true'); } catch { /* */ } });
}
