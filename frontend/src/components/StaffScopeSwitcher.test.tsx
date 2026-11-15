// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import StaffScopeSwitcher from './StaffScopeSwitcher';

afterEach(cleanup);

const counts = { me: 2, myDepartments: 15, all: 40 };
const two = [{ id: 1, name: 'Public Works', count: 9 }, { id: 2, name: 'Engineering', count: 6 }];

describe('StaffScopeSwitcher', () => {
    it('offers All Departments to admins only', () => {
        const { rerender } = render(<StaffScopeSwitcher scope="me" departmentId={null} onChange={vi.fn()} counts={counts} departments={two} showAll={false} />);
        expect(screen.queryByRole('button', { name: /All Departments/ })).toBeNull();
        rerender(<StaffScopeSwitcher scope="me" departmentId={null} onChange={vi.fn()} counts={counts} departments={two} showAll />);
        expect(screen.getByRole('button', { name: /All Departments 40/ })).toBeTruthy();
    });

    it('lists each department for someone in more than one, and picks it', () => {
        const onChange = vi.fn();
        render(<StaffScopeSwitcher scope="me" departmentId={null} onChange={onChange} counts={counts} departments={two} showAll={false} />);
        fireEvent.click(screen.getByRole('button', { name: /Engineering 6/ }));
        expect(onChange).toHaveBeenCalledWith('department', 2);
        fireEvent.click(screen.getByRole('button', { name: /My Departments 15/ }));
        expect(onChange).toHaveBeenLastCalledWith('department', null);
    });

    it('does not repeat a single department under My Departments', () => {
        render(<StaffScopeSwitcher scope="department" departmentId={null} onChange={vi.fn()} counts={counts} departments={[two[0]]} showAll={false} />);
        expect(screen.queryByRole('button', { name: /Public Works/ })).toBeNull();
        expect(screen.getByRole('button', { name: /My Departments/ }).getAttribute('aria-pressed')).toBe('true');
    });

    it('marks only the chosen department row as selected', () => {
        render(<StaffScopeSwitcher scope="department" departmentId={1} onChange={vi.fn()} counts={counts} departments={two} showAll={false} />);
        expect(screen.getByRole('button', { name: /Public Works/ }).getAttribute('aria-pressed')).toBe('true');
        expect(screen.getByRole('button', { name: /My Departments/ }).getAttribute('aria-pressed')).toBe('false');
    });
});
