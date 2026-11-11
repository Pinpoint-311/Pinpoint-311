// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import SiteHeader from './SiteHeader';
import CategoryCard, { CategoryGridSkeleton } from './CategoryCard';
import SuccessCard from './SuccessCard';

/** The pieces the town portal and the county front door share. */

// jsdom has no PointerEvent; framer-motion's keyboard press fires one.
if (typeof window.PointerEvent === 'undefined') {
    (window as unknown as { PointerEvent: unknown }).PointerEvent = class PointerEvent extends MouseEvent { };
}

afterEach(() => cleanup());

describe('SiteHeader', () => {
    it('is the portal header: home button, controls, and the 911 banner', async () => {
        const onHome = vi.fn();
        render(<SiteHeader name="Testville" onHome={onHome}><a href="/login">Staff Login</a></SiteHeader>);
        expect(screen.getByRole('navigation', { name: 'Main navigation' })).toBeTruthy();
        await userEvent.click(screen.getByRole('button', { name: 'Go to home page' }));
        expect(onHome).toHaveBeenCalledTimes(1);
        expect(screen.getByText('Testville')).toBeTruthy();
        expect(screen.getByRole('link', { name: 'Staff Login' })).toBeTruthy();
        expect(screen.getByText('Non-Emergency Only')).toBeTruthy();
    });

    it('takes a logo and its own banner wording', () => {
        render(<SiteHeader name="X" logoUrl="/logo.png" onHome={() => { }} emergencyNotice="Solo emergencias: 911" />);
        expect(screen.getByAltText('Logo').getAttribute('src')).toBe('/logo.png');
        expect(screen.getByText('Solo emergencias: 911')).toBeTruthy();
        expect(screen.queryByText('Non-Emergency Only')).toBeNull();
    });
});

describe('CategoryCard', () => {
    it('is a keyboard button named by the category', async () => {
        const onSelect = vi.fn();
        render(<CategoryCard name="Pothole" description="Holes in the road" icon="NoSuchIcon" onSelect={onSelect} />);
        const card = screen.getByRole('button', { name: /Pothole/ });
        card.focus();
        await userEvent.keyboard('{Enter}');
        expect(onSelect).toHaveBeenCalledTimes(1);
        expect(screen.getByText('Holes in the road')).toBeTruthy();
    });

    it('has a loading skeleton', () => {
        render(<CategoryGridSkeleton />);
        expect(screen.getByRole('status', { name: 'Loading services' })).toBeTruthy();
    });
});

describe('SuccessCard', () => {
    it('shows the heading, message, reference and extra notes', () => {
        render(<SuccessCard title="Request submitted" message="Thanks." requestId="REQ-1" idLabel="Reference: "><p>note</p></SuccessCard>);
        expect(screen.getByRole('heading', { level: 1, name: 'Request submitted' })).toBeTruthy();
        expect(screen.getByText('REQ-1')).toBeTruthy();
        expect(screen.getByText('Reference:')).toBeTruthy();
        expect(screen.getByText('note')).toBeTruthy();
    });

    it('leaves the reference out when there is none', () => {
        render(<SuccessCard title="Done" message="Thanks." />);
        expect(screen.queryByText(/Request ID/)).toBeNull();
    });
});
