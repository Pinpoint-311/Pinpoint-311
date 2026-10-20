// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, act } from '@testing-library/react';
import { Modal } from './Modal';

/**
 * The dialog moves focus to its first control 50 ms after opening. Under load
 * that timer fired after a person (or a test) had already moved focus inside,
 * and pulled it back to the top: a Space meant for a switch landed on Close.
 * That was the intermittent failure in PolygonLayerManager.a11y.test.tsx.
 */
describe('a dialog’s first focus', () => {
    afterEach(() => { cleanup(); vi.useRealTimers(); });

    const body = (
        <>
            <button type="button">First</button>
            <button type="button">Second</button>
        </>
    );

    it('lands on the first control when nobody has moved yet', () => {
        vi.useFakeTimers();
        render(<Modal isOpen onClose={() => {}} title="Settings">{body}</Modal>);
        act(() => { vi.advanceTimersByTime(60); });
        expect(document.activeElement?.closest('[role="dialog"]')).not.toBeNull();
        expect(document.activeElement?.textContent).not.toBe('Second');
    });

    it('leaves focus alone if it is already inside the dialog', () => {
        vi.useFakeTimers();
        render(<Modal isOpen onClose={() => {}} title="Settings">{body}</Modal>);
        const second = screen.getByRole('button', { name: 'Second' });
        second.focus();
        act(() => { vi.advanceTimersByTime(60); });
        expect(document.activeElement).toBe(second);
    });

    it('does not fire after the dialog has gone', () => {
        vi.useFakeTimers();
        const { unmount } = render(<Modal isOpen onClose={() => {}} title="Settings">{body}</Modal>);
        unmount();
        const outside = document.createElement('button');
        document.body.appendChild(outside);
        outside.focus();
        act(() => { vi.advanceTimersByTime(60); });
        expect(document.activeElement).toBe(outside);
        outside.remove();
    });
});
