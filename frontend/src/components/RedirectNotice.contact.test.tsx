// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import RedirectNotice from './RedirectNotice';

describe('using the agency contact details', () => {
    afterEach(cleanup);
    it('reports which one was used, for the statistics', async () => {
        const onContact = vi.fn();
        render(<RedirectNotice jurisdiction="NJDOT" contacts={[{ name: 'NJDOT', phone: '609-555-0100', url: 'njdot.example.gov' }]}
            onContact={onContact} />);
        const call = screen.getByText('609-555-0100').closest('a')!;
        call.addEventListener('click', e => e.preventDefault());
        await userEvent.click(call);
        expect(onContact).toHaveBeenCalledWith('phone');
    });
});
