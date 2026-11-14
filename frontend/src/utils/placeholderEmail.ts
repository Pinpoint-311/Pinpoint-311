/**
 * Intake keeps a placeholder address when a resident gave none: a phone or
 * walk-in caller (manual-<id>@intake.local), a connector import
 * (integration-<platform>@intake.local), a retention wipe (archived-<id>@
 * retention.local). The column cannot be empty, but nothing is ever sent to
 * these, so staff screens show "No email given" instead of the address.
 * Matches the backend's rule in core/resident_index.normalise_email.
 */
export function isPlaceholderEmail(email: string | null | undefined): boolean {
    const v = (email || '').trim().toLowerCase();
    if (!v) return true;
    const domain = v.split('@').pop() || '';
    return !v.includes('@') || domain === 'local' || domain.endsWith('.local');
}
