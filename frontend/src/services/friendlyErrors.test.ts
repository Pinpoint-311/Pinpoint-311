import { describe, it, expect, vi, afterEach } from 'vitest';
import { api, friendlyHttpMessage, NETWORK_FAILURE_MESSAGE } from './api';

/**
 * Errors reach people in a banner or a dialog, so they have to be sentences.
 * A proxy's HTML page while the server restarts used to surface as "Request
 * failed", and an unreachable server as the browser's "Failed to fetch".
 */
describe('error messages a person can act on', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('turns a status with no message into a sentence', () => {
        expect(friendlyHttpMessage(502)).toMatch(/restarting or busy/);
        expect(friendlyHttpMessage(500)).toMatch(/went wrong on the server/);
        expect(friendlyHttpMessage(413)).toMatch(/too large/);
        expect(friendlyHttpMessage(429)).toMatch(/Wait a minute/);
    });

    it("uses it when the server's answer is not JSON", async () => {
        vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>502 Bad Gateway</html>', { status: 502 })));
        await expect(api.getServices()).rejects.toThrow(/restarting or busy/);
    });

    it("keeps the server's own message when it sends one", async () => {
        vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail: 'Name is taken.' }), { status: 400 })));
        await expect(api.getServices()).rejects.toThrow('Name is taken.');
    });

    it('says the server is unreachable instead of "Failed to fetch"', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch'); }));
        await expect(api.getServices()).rejects.toThrow(NETWORK_FAILURE_MESSAGE);
    });
});
