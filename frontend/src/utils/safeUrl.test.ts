import { describe, expect, it } from 'vitest';
import { safeHttpsUrl, safeImageUrl } from './safeUrl';

describe('safe URLs', () => {
    it('keeps web, same-site and inline image addresses', () => {
        expect(safeImageUrl('https://x.example/a.jpg')).toBe('https://x.example/a.jpg');
        expect(safeImageUrl('/api/media/1')).toBe('/api/media/1');
        expect(safeImageUrl('data:image/png;base64,AAA')).toBe('data:image/png;base64,AAA');
    });
    it('drops script and other schemes', () => {
        for (const bad of ['javascript:alert(1)', ' JavaScript:alert(1)', 'data:text/html,x', '//evil.example/x', '', null]) {
            expect(safeImageUrl(bad)).toBeNull();
        }
        expect(safeHttpsUrl('http://x.example')).toBeNull();
        expect(safeHttpsUrl('https://x.example/r')).toBe('https://x.example/r');
    });
});
