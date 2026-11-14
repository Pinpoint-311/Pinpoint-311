import { describe, it, expect } from 'vitest';
import { isPlaceholderEmail } from './placeholderEmail';

describe('isPlaceholderEmail', () => {
    it('treats intake, connector and retention placeholders as no email', () => {
        expect(isPlaceholderEmail('manual-c94e169f@intake.local')).toBe(true);
        expect(isPlaceholderEmail('integration-seeclickfix@intake.local')).toBe(true);
        expect(isPlaceholderEmail('archived-12@retention.local')).toBe(true);
        expect(isPlaceholderEmail('')).toBe(true);
        expect(isPlaceholderEmail(null)).toBe(true);
    });
    it('keeps real addresses', () => {
        expect(isPlaceholderEmail('resident@example.com')).toBe(false);
        expect(isPlaceholderEmail('clerk@town.nj.us')).toBe(false);
    });
});
