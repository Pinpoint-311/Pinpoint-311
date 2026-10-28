import { describe, it, expect, vi } from 'vitest';
import { withSafeDestroy } from './registry';

describe('tearing a map down', () => {
    it('never throws into React, even when the provider half-loaded', () => {
        const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
        const renderer = withSafeDestroy({ destroy() { throw new TypeError("Cannot read properties of undefined (reading 'remove')"); } } as any);
        expect(() => renderer.destroy()).not.toThrow();
        expect(warn).toHaveBeenCalled();
        warn.mockRestore();
    });

    it('still runs the provider teardown', () => {
        const destroy = vi.fn();
        withSafeDestroy({ destroy } as any).destroy();
        expect(destroy).toHaveBeenCalledOnce();
    });
});
