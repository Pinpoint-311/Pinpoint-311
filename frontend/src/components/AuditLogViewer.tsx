import { Fragment, useState, useEffect, useCallback, useId } from 'react';
import { Shield, ShieldCheck, ShieldAlert, Download, RefreshCw, AlertCircle, CheckCircle, XCircle, User, ChevronLeft, ChevronRight, ChevronDown, Sparkles } from 'lucide-react';
import { AccordionSection, Chip } from './ui';
import { humanize, humanizeTitle } from '../utils/humanize';
import { useOptionalAnnounce } from './liveAnnounce';

interface AuditLog {
    id: number;
    event_type: string;
    success: boolean;
    username: string | null;
    ip_address: string | null;
    user_agent: string | null;
    timestamp: string;
    failure_reason: string | null;
    details: any;
}

interface AuditStats {
    total_events: number;
    successful_logins: number;
    failed_logins: number;
    total_logouts: number;
    unique_users: number;
    recent_failures: number;
}

/** GET /api/audit/verify-integrity: the hash chain recomputed from stored rows. */
interface IntegrityReport {
    integrity_valid: boolean;
    total_entries: number;
    legacy_entries: number;
    verified_entries: number;
    anchors_checked: number;
    first_break: {
        id: number;
        timestamp: string | null;
        reason: string;
        expected_hash_prefix: string | null;
        stored_hash_prefix: string | null;
    } | null;
}

type Details = Record<string, any>;

const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'}`;
const listOf = (v: unknown): string => Array.isArray(v) ? v.join(', ') : String(v ?? '');

/** One sentence per event type: who did what to what — the "who" and "when"
 * are their own columns, so the sentence carries the "what".
 *
 * "connector_alerts_muted" with a details blob nobody could see read as
 * noise; "Muted alert emails for sms for 7 days" is a row a clerk can answer
 * a question from. Each template reads only the keys its backend writer
 * actually sends; an event type with no template (or whose details are
 * missing the expected keys) falls through to a readable key: value list
 * rather than raw JSON or a dash. */
const EVENT_SENTENCES: Record<string, (d: Details) => string | null> = {
    login_success: d => d.mfa_type ? `Signed in (MFA: ${humanize(d.mfa_type)})` : 'Signed in',
    logout: () => 'Signed out',
    session_expired: () => 'Session expired',
    role_changed: d => (d.old_role && d.new_role)
        ? `Role changed from ${humanize(d.old_role)} to ${humanize(d.new_role)}${d.changed_by ? ` by ${d.changed_by}` : ''}`
        : null,
    // The backstop middleware already writes its own sentence.
    admin_change: d => typeof d.action === 'string' && d.action
        ? d.action
        : (d.method && d.path ? `${d.method} ${d.path}` : null),
    connector_alerts_muted: d => d.connector
        ? `Muted alert emails for ${d.connector}${d.days ? ` for ${plural(d.days, 'day')}` : ''}`
        : null,
    connector_alerts_unmuted: d => d.connector ? `Unmuted alert emails for ${d.connector}` : null,
    'setup.complete': () => 'Marked the setup guide as complete',
    'secret_store.choose': d => d.store ? `Chose ${humanize(d.store)} as the secret store` : null,
    provider_saved: d => {
        if (!d.capability || !d.provider) return null;
        let s = `Selected ${humanizeTitle(d.provider)} as the ${humanize(d.capability)} provider`;
        if (d.model) s += ` (model ${d.model})`;
        if (Array.isArray(d.settings_updated) && d.settings_updated.length) {
            s += `; updated ${listOf(d.settings_updated)}`;
        }
        return s;
    },
    secret_saved: d => d.key_name
        ? (d.configured === false
            ? `Cleared the ${d.key_name} credential`
            : `Saved the ${d.key_name} credential${d.stored_in === 'secret_manager' ? ' to the secret store' : ''}`)
        : null,
    capability_switches_changed: d => {
        const on = Array.isArray(d.turned_on) ? d.turned_on : [];
        const off = Array.isArray(d.turned_off) ? d.turned_off : [];
        const parts = [];
        if (on.length) parts.push(`Turned on ${on.join(', ')}`);
        if (off.length) parts.push(`${on.length ? 'turned' : 'Turned'} off ${off.join(', ')}`);
        return parts.length ? parts.join('; ') : null;
    },
    user_created: d => d.target_username
        ? `Created account ${d.target_username}${d.role ? ` with role ${humanize(d.role)}` : ''}`
        : null,
    user_updated: d => d.target_username
        ? `Updated account ${d.target_username}`
            + (d.role ? ` — role set to ${humanize(d.role)}` : '')
            + (Array.isArray(d.fields) && d.fields.length ? ` (changed: ${listOf(d.fields)})` : '')
        : null,
    user_deleted: d => d.target_username
        ? `Deleted account ${d.target_username}${d.role ? ` (${humanize(d.role)})` : ''}`
        : null,
    user_password_reset: d => d.target_username ? `Reset the password for ${d.target_username}` : null,
    user_sessions_revoked: d => d.target_username ? `Signed ${d.target_username} out on every device` : null,
    department_created: d => d.name ? `Created department "${d.name}"` : null,
    department_deleted: d => d.name ? `Deleted department "${d.name}"` : null,
    department_updated: d => d.name
        ? `Updated department "${d.name}"` + (Array.isArray(d.fields) && d.fields.length ? ` (changed: ${listOf(d.fields)})` : '')
        : null,
    service_updated: d => `Updated service category "${d.service_name || d.service_code || '?'}"`
        + (Array.isArray(d.fields) && d.fields.length ? ` (changed: ${listOf(d.fields)})` : ''),
    service_created: d => `Created service category "${d.service_name || d.service_code || '?'}"`,
    service_deleted: d => `Deleted service category "${d.service_name || d.service_code || '?'}"`,
    service_public_visibility: d => `${d.hidden_from_public ? 'Hid' : 'Showed'} the "${d.service_name || d.service_code || '?'}" category ${d.hidden_from_public ? 'from' : 'on'} the public map and list`,
    service_toggled: d => d.service_code
        ? `Turned ${d.is_active ? 'on' : 'off'} the ${d.service_code} service category`
        : null,
    public_records_export: d => typeof d.records === 'number'
        ? `Exported ${plural(d.records, 'record')} to CSV`
            + (Array.isArray(d.sensitive_fields) && d.sensitive_fields.length
                ? ` including sensitive fields (${listOf(d.sensitive_fields)})` : '')
        : null,
    data_export_pii: d => `Exported service requests including residents' personal details (${d.format || 'csv'})`,
    // Resident history. The searched-for email or name is never recorded --
    // only that a lookup happened, on which report or by which kind, and the count.
    resident_history_viewed: d => d.service_request_id
        ? `Viewed other reports from the resident on ${d.service_request_id}`
            + (typeof d.results === 'number' ? ` (${d.results} ${d.results === 1 ? 'match' : 'matches'})` : '')
        : null,
    resident_search: d => `Searched reports by resident ${d.searched_by === 'name' ? 'name' : 'email'}`
        + (typeof d.results === 'number' ? ` (${d.results} ${d.results === 1 ? 'match' : 'matches'})` : ''),
    backup_key_generated: () => 'Generated a new backup encryption key',
    pii_reencryption: d => `Re-encrypted resident records (${plural(d.rows ?? 0, 'row')}, ${plural(d.fields ?? 0, 'field')})`,
    gcp_configured: d => d.project_id ? `Connected Google Cloud project ${d.project_id}` : null,
    auth0_configured: d => d.domain ? `Connected Auth0 tenant ${d.domain}` : null,
    version_deployed: d => d.to_sha ? `Deployed version ${d.to_sha}` : null,
    version_deployment_failed: d => d.target_ref ? `Deployment of ${d.target_ref} failed and was rolled back` : null,
    onboarding_redeemed: () => 'Signed in with a one-time onboarding link',
    // Secure upgrades (docs/design/secure-upgrades.md, Phase 3)
    upgrade_request_created: d => `Requested ${upgradeWhat(d)} (#${d.request_id ?? '?'})`
        + (d.status === 'pending_approval' ? ', waiting for a second admin' : '')
        + (d.allow_destructive ? ', destructive migration allowed' : '')
        + (d.scheduled_for ? `, scheduled for ${new Date(d.scheduled_for).toLocaleString()}` : ''),
    upgrade_request_refused: d => `Refused a request for ${upgradeWhat(d)}`,
    upgrade_request_approved: d => `Approved ${upgradeWhat(d)} (#${d.request_id ?? '?'})${d.requested_by ? `, requested by ${d.requested_by}` : ''}`,
    upgrade_request_approval_refused: d => `Was refused approving ${upgradeWhat(d)} (#${d.request_id ?? '?'})`,
    upgrade_request_cancelled: d => `Cancelled ${upgradeWhat(d)} (#${d.request_id ?? '?'})`,
    upgrade_request_claimed: d => `The host updater started ${upgradeWhat(d)} (#${d.request_id ?? '?'})`,
    upgrade_request_finished: d => `The host updater finished ${upgradeWhat(d)} (#${d.request_id ?? '?'}): ${humanize(d.status || d.outcome || 'unknown')}`,
    upgrade_request_marked_failed: d => `Marked ${upgradeWhat(d)} (#${d.request_id ?? '?'}) failed${d.note ? `: ${d.note}` : ''}`,
    upgrade_request_late_report: d => `Refused a late report from the host updater for #${d.request_id ?? '?'} (${humanize(d.outcome || 'finished')})`,
    upgrade_settings_changed: d => `Turned two-person approval for upgrades ${d.require_two_person_approval ? 'on' : 'off'}`,
    updater_token_created: d => `Created updater token ${d.prefix ?? ''}${d.label ? ` (${d.label})` : ''}`.trim(),
    updater_token_revoked: d => `Revoked updater token ${d.prefix ?? ''}${d.label ? ` (${d.label})` : ''}`.trim(),
};

function upgradeWhat(d: Details): string {
    if (d.action === 'upgrade') return `an upgrade to ${d.target_tag ?? 'a release'}`;
    if (d.action === 'rollback') return 'a rollback';
    if (d.action === 'restart') return 'a restart';
    return 'an upgrade';
}

/** The fallback, and the expanded view: every detail as a readable
 * "key: value" pair instead of raw JSON. Values are shallow — an array joins,
 * a nested object stringifies — because the payloads are written flat. */
/** "Name: Potholes → Pothole" lines the backstop writes for an edited item. */
export const changeLines = (details: unknown): string[] => {
    const c = (details && typeof details === 'object') ? (details as Details).changes : null;
    return Array.isArray(c) ? c.filter((x): x is string => typeof x === 'string') : [];
};

// Shown as their own list (changes) or folded into the sentence (target).
const OWN_ROWS = new Set(['changes', 'target']);

const detailEntries = (details: unknown): Array<[string, string]> => {
    if (!details || typeof details !== 'object') return [];
    return Object.entries(details as Details)
        .filter(([k, v]) => !OWN_ROWS.has(k) && v !== null && v !== undefined && v !== '')
        .map(([k, v]) => [
            humanize(k),
            Array.isArray(v) ? v.join(', ')
                : typeof v === 'object' ? JSON.stringify(v)
                : String(v),
        ]);
};

const describeEvent = (eventType: string, details: unknown): string => {
    const template = EVENT_SENTENCES[eventType];
    const d = (details && typeof details === 'object') ? details as Details : {};
    const sentence = template ? template(d) : null;
    if (sentence) return sentence;
    return detailEntries(details).map(([k, v]) => `${k}: ${v}`).join(' · ');
};

export default function AuditLogViewer() {
    const [logs, setLogs] = useState<AuditLog[]>([]);
    const [stats, setStats] = useState<AuditStats | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [expandedId, setExpandedId] = useState<number | null>(null);

    const [currentPage, setCurrentPage] = useState(1);
    const [pageSize, setPageSize] = useState(25);
    const [totalCount, setTotalCount] = useState(0);

    const [filterEventType, setFilterEventType] = useState('all');
    const [filterSuccess, setFilterSuccess] = useState('all');
    const [filterUsername, setFilterUsername] = useState('');
    const [startDate, setStartDate] = useState('');
    const [endDate, setEndDate] = useState('');
    const [quickRange, setQuickRange] = useState<string>('7');
    const [exportError, setExportError] = useState<string | null>(null);
    const [integrity, setIntegrity] = useState<IntegrityReport | null>(null);
    const [integrityError, setIntegrityError] = useState<string | null>(null);
    const [verifying, setVerifying] = useState(false);

    const announce = useOptionalAnnounce();

    /* Every filter control here had a sibling <label> with no htmlFor and no id
       on the control, so the whole filter bar reached assistive tech unnamed —
       six controls announced as just "combo box". */
    const fieldId = useId();
    const id = (name: string) => `${fieldId}-${name}`;

    const totalPages = Math.ceil(totalCount / pageSize);

    const applyQuickRange = useCallback((days: string) => {
        setQuickRange(days);
        const end = new Date();
        const start = new Date();

        if (days === 'today') {
            start.setHours(0, 0, 0, 0);
        } else if (days === 'custom') {
            return;
        } else {
            start.setDate(start.getDate() - parseInt(days));
        }

        setEndDate(end.toISOString().split('T')[0]);
        setStartDate(start.toISOString().split('T')[0]);
    }, []);

    useEffect(() => {
        applyQuickRange('7');
    }, [applyQuickRange]);

    const fetchLogs = async () => {
        setIsLoading(true);
        setError(null);

        try {
            const token = localStorage.getItem('token');

            const params = new URLSearchParams();
            if (filterEventType !== 'all') params.append('event_type', filterEventType);
            if (filterSuccess !== 'all') params.append('success', filterSuccess);
            if (filterUsername) params.append('username', filterUsername);
            if (startDate) params.append('start_date', startDate);
            if (endDate) params.append('end_date', endDate);
            params.append('page', currentPage.toString());
            params.append('page_size', pageSize.toString());

            const response = await fetch(`/api/audit/logs?${params}`, {
                headers: { 'Authorization': `Bearer ${token}` },
            });

            if (!response.ok) {
                throw new Error(`The audit log didn't load (error ${response.status}). Try again.`);
            }

            const data = await response.json();
            setLogs(data.logs || []);
            const total = data.total_count || data.logs?.length || 0;
            setTotalCount(total);
            // Filtering rewrites the table in place with no visible movement;
            // without this the result count is a silent change (WCAG 4.1.3).
            announce(`${total.toLocaleString()} audit ${total === 1 ? 'entry' : 'entries'} match the current filters.`);

            const statsResponse = await fetch('/api/audit/stats', {
                headers: { 'Authorization': `Bearer ${token}` },
            });

            if (statsResponse.ok) {
                const statsData = await statsResponse.json();
                setStats(statsData);
            }
        } catch (err: any) {
            const message = err.message || "The audit log didn't load. Try again.";
            setError(message);
            announce(message, 'assertive');
        } finally {
            setIsLoading(false);
        }
    };

    useEffect(() => {
        if (startDate && endDate) {
            fetchLogs();
        }
    }, [filterEventType, filterSuccess, currentPage, pageSize, startDate, endDate]);

    useEffect(() => {
        setCurrentPage(1);
    }, [filterEventType, filterSuccess, filterUsername, startDate, endDate, pageSize]);

    const handleExport = async () => {
        try {
            const token = localStorage.getItem('token');
            const params = new URLSearchParams();
            if (filterEventType !== 'all') params.append('event_type', filterEventType);
            if (filterSuccess !== 'all') params.append('success', filterSuccess);
            if (filterUsername) params.append('username', filterUsername);
            if (startDate) params.append('start_date', startDate);
            if (endDate) params.append('end_date', endDate);

            const response = await fetch(`/api/audit/export?${params}`, {
                headers: { 'Authorization': `Bearer ${token}` },
            });

            if (!response.ok) {
                /* A failed export used to fall through this if and return
                   silently: no file, no message, nothing to distinguish it from
                   a browser that swallowed the download. */
                const message = `Export failed (${response.status}). The audit log was not downloaded.`;
                setExportError(message);
                announce(message, 'assertive');
                return;
            }
            {
                const blob = await response.blob();
                const url = window.URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `audit_logs_${new Date().toISOString().split('T')[0]}.csv`;
                document.body.appendChild(a);
                a.click();
                window.URL.revokeObjectURL(url);
                document.body.removeChild(a);
            }
            setExportError(null);
        } catch (err) {
            console.error('Export failed:', err);
            const message = 'Export failed. The audit log was not downloaded.';
            setExportError(message);
            announce(message, 'assertive');
        }
    };

    const handleVerify = async () => {
        setVerifying(true);
        setIntegrityError(null);
        try {
            const token = localStorage.getItem('token');
            const response = await fetch('/api/audit/verify-integrity', {
                headers: { 'Authorization': `Bearer ${token}` },
            });
            if (!response.ok) throw new Error(`Integrity check failed (${response.status}).`);
            const report: IntegrityReport = await response.json();
            setIntegrity(report);
            if (report.integrity_valid) {
                announce(`Audit log verified: ${report.verified_entries.toLocaleString()} entries intact.`);
            } else if (report.first_break) {
                announce(`Audit log chain broken at entry ${report.first_break.id}: ${report.first_break.reason}`, 'assertive');
            }
        } catch (err: any) {
            const message = err?.message || 'Integrity check failed.';
            setIntegrity(null);
            setIntegrityError(message);
            announce(message, 'assertive');
        } finally {
            setVerifying(false);
        }
    };

    const handleSearch = () => {
        setCurrentPage(1);
        fetchLogs();
    };

    const getEventIcon = (eventType: string, success: boolean) => {
        if (!success) return XCircle;
        if (eventType.includes('login')) return CheckCircle;
        if (eventType.includes('logout')) return User;
        if (eventType.includes('emergency')) return Sparkles;
        return Shield;
    };

    const getEventLabel = (eventType: string) => {
        const labels: Record<string, string> = {
            'login_success': 'Login Success',
            'login_failed': 'Login Failed',
            'logout': 'Logout',
            'role_changed': 'Role Changed',
            'mfa_enrolled': 'MFA Enrolled',
            'mfa_disabled': 'MFA Disabled',
            'password_changed': 'Password Changed',
            'session_expired': 'Session Expired',
            'account_locked': 'Account Locked',
            'account_unlocked': 'Account Unlocked',
            'emergency_access_success': 'Emergency Access',
            'emergency_access_failed': 'Emergency Access Failed',
            // Dots defeat the generic snake_case fallback below.
            'setup.complete': 'Setup Completed',
            'secret_store.choose': 'Secret Store Chosen',
            'connector_alerts_muted': 'Alerts Muted',
            'connector_alerts_unmuted': 'Alerts Unmuted',
            'data_export_pii': 'PII Export',
            'public_records_export': 'Records Export',
            'capability_switches_changed': 'Integrations Switched',
            'provider_saved': 'Provider Saved',
            'secret_saved': 'Credential Saved',
        };
        return labels[eventType] || humanizeTitle(eventType);
    };

    const formatTimestamp = (timestamp: string) => {
        return new Date(timestamp).toLocaleString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
            hour: '2-digit',
            minute: '2-digit',
        });
    };

    // Common input style
    const inputStyle = "bg-white/10 border border-white/20 rounded-lg px-4 py-3 text-white focus:outline-none focus:ring-2 focus:ring-indigo-400 text-sm";
    const labelStyle = "block text-sm font-medium text-white/70 mb-2";

    return (
        <AccordionSection
            title="Audit Logs"
            subtitle="Authentication event logging (NIST 800-53 compliant)"
            icon={Shield}
            iconClassName="text-indigo-400"
            badge={
                stats ? (
                    <span className="px-2.5 py-1 text-xs font-medium bg-indigo-500/20 text-indigo-300 rounded-md border border-indigo-500/30">
                        {stats.total_events.toLocaleString()} Events
                    </span>
                ) : undefined
            }
        >
            <div className="space-y-8">
                {/* Filters */}
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                    <div>
                        <label htmlFor={id('range')} className={labelStyle}>Time Range</label>
                        <select
                            id={id('range')}
                            value={quickRange}
                            onChange={(e) => applyQuickRange(e.target.value)}
                            className={inputStyle + " w-full"}
                        >
                            <option value="today" className="bg-slate-800">Today</option>
                            <option value="7" className="bg-slate-800">Last 7 Days</option>
                            <option value="30" className="bg-slate-800">Last 30 Days</option>
                            <option value="90" className="bg-slate-800">Last 90 Days</option>
                            <option value="365" className="bg-slate-800">Last Year</option>
                            <option value="custom" className="bg-slate-800">Custom Range</option>
                        </select>
                    </div>

                    <div>
                        <label htmlFor={id('event-type')} className={labelStyle}>Event Type</label>
                        <select
                            id={id('event-type')}
                            value={filterEventType}
                            onChange={(e) => setFilterEventType(e.target.value)}
                            className={inputStyle + " w-full"}
                        >
                            <option value="all" className="bg-slate-800">All Events</option>
                            <optgroup label="Sign-in">
                                <option value="login_success" className="bg-slate-800">Login Success</option>
                                <option value="login_failed" className="bg-slate-800">Login Failed</option>
                                <option value="logout" className="bg-slate-800">Logout</option>
                                <option value="emergency_access_success" className="bg-slate-800">Emergency Access</option>
                            </optgroup>
                            <optgroup label="Admin actions">
                                <option value="admin_change" className="bg-slate-800">Admin Change</option>
                                <option value="user_created" className="bg-slate-800">Account Created</option>
                                <option value="user_updated" className="bg-slate-800">Account Updated</option>
                                <option value="user_deleted" className="bg-slate-800">Account Deleted</option>
                                <option value="provider_saved" className="bg-slate-800">Provider Saved</option>
                                <option value="secret_saved" className="bg-slate-800">Credential Saved</option>
                                <option value="capability_switches_changed" className="bg-slate-800">Integrations Switched</option>
                                <option value="connector_alerts_muted" className="bg-slate-800">Alerts Muted</option>
                                <option value="public_records_export" className="bg-slate-800">Records Export</option>
                                <option value="data_export_pii" className="bg-slate-800">PII Export</option>
                                <option value="resident_history_viewed" className="bg-slate-800">Resident History Viewed</option>
                                <option value="resident_search" className="bg-slate-800">Resident Search</option>
                            </optgroup>
                            <optgroup label="Upgrades">
                                <option value="upgrade_request_created" className="bg-slate-800">Upgrade Requested</option>
                                <option value="upgrade_request_approved" className="bg-slate-800">Upgrade Approved</option>
                                <option value="upgrade_request_cancelled" className="bg-slate-800">Upgrade Cancelled</option>
                                <option value="upgrade_request_finished" className="bg-slate-800">Upgrade Finished</option>
                                <option value="upgrade_settings_changed" className="bg-slate-800">Approval Setting Changed</option>
                                <option value="updater_token_created" className="bg-slate-800">Updater Token Created</option>
                                <option value="updater_token_revoked" className="bg-slate-800">Updater Token Revoked</option>
                            </optgroup>
                        </select>
                    </div>

                    <div>
                        <label htmlFor={id('status')} className={labelStyle}>Status</label>
                        <select
                            id={id('status')}
                            value={filterSuccess}
                            onChange={(e) => setFilterSuccess(e.target.value)}
                            className={inputStyle + " w-full"}
                        >
                            <option value="all" className="bg-slate-800">All</option>
                            <option value="true" className="bg-slate-800">Success Only</option>
                            <option value="false" className="bg-slate-800">Failed Only</option>
                        </select>
                    </div>

                    <div>
                        <label htmlFor={id('username')} className={labelStyle}>Username</label>
                        <input
                            type="text"
                            id={id('username')}
                            value={filterUsername}
                            onChange={(e) => setFilterUsername(e.target.value)}
                            onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                            placeholder="Search by username..."
                            className={inputStyle + " w-full placeholder:text-white/40"}
                        />
                    </div>
                </div>

                {/* Custom Date Range */}
                {quickRange === 'custom' && (
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                        <div>
                            <label htmlFor={id('from-date')} className={labelStyle}>From Date</label>
                            <input
                                type="date"
                                id={id('from-date')}
                            value={startDate}
                                onChange={(e) => setStartDate(e.target.value)}
                                className={inputStyle + " w-full"}
                            />
                        </div>
                        <div>
                            <label htmlFor={id('to-date')} className={labelStyle}>To Date</label>
                            <input
                                type="date"
                                id={id('to-date')}
                            value={endDate}
                                onChange={(e) => setEndDate(e.target.value)}
                                className={inputStyle + " w-full"}
                            />
                        </div>
                    </div>
                )}

                {/* Actions */}
                <div className="flex gap-3">
                    <button
                        onClick={fetchLogs}
                        disabled={isLoading}
                        className="flex items-center gap-2 px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg transition-colors disabled:opacity-50 font-medium"
                    >
                        <RefreshCw className={`w-4 h-4 ${isLoading ? 'animate-spin' : ''}`} aria-hidden="true" />
                        Refresh
                    </button>
                    <button
                        onClick={handleExport}
                        className="flex items-center gap-2 px-5 py-2.5 bg-white/10 hover:bg-white/20 text-white rounded-lg transition-colors"
                    >
                        <Download className="w-4 h-4" aria-hidden="true" />
                        Export CSV
                    </button>
                    <button
                        type="button"
                        onClick={handleVerify}
                        disabled={verifying}
                        className="btn-outline btn-outline-md"
                    >
                        <ShieldCheck className={`w-4 h-4 ${verifying ? 'animate-pulse' : ''}`} aria-hidden="true" />
                        {verifying ? 'Verifying…' : 'Verify integrity'}
                    </button>
                </div>

                {/* Integrity result. Visual only; the outcome is announced
                    through announce() (one live region, see the error strip). */}
                {(integrity || integrityError) && (
                    <div
                        data-testid="integrity-result"
                        className={`rounded-xl border p-4 text-sm space-y-2 ${integrity?.integrity_valid
                            ? 'bg-emerald-500/10 border-emerald-500/30'
                            : 'bg-red-500/10 border-red-500/30'}`}
                    >
                        {integrityError ? (
                            <div className="flex items-center gap-2 text-red-300">
                                <AlertCircle className="w-4 h-4" aria-hidden="true" />
                                {integrityError}
                            </div>
                        ) : integrity && integrity.integrity_valid ? (
                            <div className="flex flex-wrap items-center gap-2">
                                <Chip size="sm" tone="success" icon={ShieldCheck}>Chain intact</Chip>
                                <span className="text-white/90">
                                    ✓ {integrity.verified_entries.toLocaleString()} {integrity.verified_entries === 1 ? 'entry' : 'entries'} verified
                                </span>
                                {integrity.legacy_entries > 0 && (
                                    <Chip size="sm" tone="neutral">
                                        {integrity.legacy_entries.toLocaleString()} legacy {integrity.legacy_entries === 1 ? 'entry' : 'entries'} (before verification; not checked)
                                    </Chip>
                                )}
                                {integrity.anchors_checked > 0 && (
                                    <Chip size="sm" tone="info">
                                        {integrity.anchors_checked} nightly {integrity.anchors_checked === 1 ? 'anchor' : 'anchors'} matched
                                    </Chip>
                                )}
                            </div>
                        ) : integrity?.first_break ? (
                            <>
                                <div className="flex flex-wrap items-center gap-2">
                                    <Chip size="sm" tone="danger" icon={ShieldAlert}>Chain broken</Chip>
                                    <span className="text-white/90">
                                        Entry #{integrity.first_break.id}
                                        {integrity.first_break.timestamp ? ` (${formatTimestamp(integrity.first_break.timestamp)})` : ''}
                                        : {integrity.first_break.reason}
                                    </span>
                                </div>
                                {(integrity.first_break.expected_hash_prefix || integrity.first_break.stored_hash_prefix) && (
                                    <div className="font-mono text-xs text-white/70">
                                        expected {integrity.first_break.expected_hash_prefix ?? '—'}… · stored {integrity.first_break.stored_hash_prefix ?? '—'}…
                                    </div>
                                )}
                                <div className="text-white/60 text-xs">
                                    {integrity.verified_entries.toLocaleString()} entries verified before the break
                                    {integrity.legacy_entries > 0 ? `; ${integrity.legacy_entries.toLocaleString()} legacy entries not checked` : ''}.
                                </div>
                            </>
                        ) : null}
                    </div>
                )}

                {/* Table */}
                <div className="bg-white/5 border border-white/10 rounded-xl overflow-hidden" aria-busy={isLoading}>
                    {/* Purely visual. This strip used to carry role="alert" as
                        well as being pushed through announce() at the point of
                        failure, and the two cancelled each other out: a second
                        assertive region written in the same commit as the app's
                        own means a screen reader speaks neither, so a failed
                        fetch or export was silent for the reader who had no
                        other way to know the table had not refreshed. */}
                    {(error || exportError) && (
                        <div className="p-4 bg-red-500/10 border-b border-red-500/20 flex items-center gap-3">
                            <AlertCircle className="w-5 h-5 text-red-400" aria-hidden="true" />
                            <span className="text-red-400 text-sm">{error || exportError}</span>
                        </div>
                    )}

                    {isLoading ? (
                        <div className="p-16 text-center">
                            <RefreshCw className="w-8 h-8 animate-spin mx-auto mb-4 text-indigo-400" aria-hidden="true" />
                            <div className="text-white/50">Loading audit logs...</div>
                        </div>
                    ) : logs.length === 0 ? (
                        <div className="p-16 text-center text-white/50">
                            No audit logs found for selected filters.
                        </div>
                    ) : (
                        <>
                            <div className="overflow-x-auto">
                                <table className="w-full">
                                    <thead>
                                        <tr className="border-b border-white/10 text-left bg-white/5">
                                            <th scope="col" className="px-6 py-4 text-xs font-semibold text-white/60 uppercase tracking-wider">Event</th>
                                            <th scope="col" className="px-6 py-4 text-xs font-semibold text-white/60 uppercase tracking-wider">User</th>
                                            <th scope="col" className="px-6 py-4 text-xs font-semibold text-white/60 uppercase tracking-wider">IP Address</th>
                                            <th scope="col" className="px-6 py-4 text-xs font-semibold text-white/60 uppercase tracking-wider">Timestamp</th>
                                            <th scope="col" className="px-6 py-4 text-xs font-semibold text-white/60 uppercase tracking-wider">Details</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-white/5">
                                        {logs.map((log) => {
                                            const sentence = describeEvent(log.event_type, log.details);
                                            const entries = detailEntries(log.details);
                                            const changes = changeLines(log.details);
                                            const expandable = entries.length > 0 || changes.length > 3 || !!log.user_agent;
                                            const expanded = expandedId === log.id;
                                            return (
                                                <Fragment key={log.id}>
                                                    <tr
                                                        className={`hover:bg-white/5 transition-colors ${expandable ? 'cursor-pointer' : ''}`}
                                                        onClick={() => expandable && setExpandedId(expanded ? null : log.id)}
                                                    >
                                                        <td className="px-6 py-4">
                                                            <div className="flex items-center gap-3">
                                                                <Chip
                                                                    size="sm"
                                                                    tone={log.success ? (log.event_type.includes('emergency') ? 'accent' : 'success') : 'danger'}
                                                                    icon={getEventIcon(log.event_type, log.success)}
                                                                >
                                                                    {getEventLabel(log.event_type)}
                                                                </Chip>
                                                                {/* Success and failure were carried by icon shape and
                                                                    colour alone (WCAG 1.4.1) -- identical text otherwise. */}
                                                                <span className="sr-only">{log.success ? 'Succeeded' : 'Failed'}</span>
                                                            </div>
                                                        </td>
                                                        <td className="px-6 py-4 text-sm text-white/80">{log.username || 'Unknown'}</td>
                                                        <td className="px-6 py-4 text-sm text-white/50 font-mono">{log.ip_address || '-'}</td>
                                                        <td className="px-6 py-4 text-sm text-white/60">{formatTimestamp(log.timestamp)}</td>
                                                        <td className="px-6 py-4 text-sm">
                                                            <div className="flex items-start gap-2">
                                                                <div className="min-w-0">
                                                                    {sentence && (
                                                                        <span className="text-white/80">{sentence}</span>
                                                                    )}
                                                                    {changes.length > 0 && (
                                                                        <ul className="mt-1 space-y-0.5 text-xs text-white/60">
                                                                            {changes.slice(0, 3).map(c => (
                                                                                <li key={c} className="flex gap-1.5"><span aria-hidden="true">·</span><span>{c}</span></li>
                                                                            ))}
                                                                            {changes.length > 3 && !expanded && (
                                                                                <li className="text-white/40">+{changes.length - 3} more</li>
                                                                            )}
                                                                        </ul>
                                                                    )}
                                                                    {log.failure_reason && (
                                                                        <div className="text-red-400">{log.failure_reason}</div>
                                                                    )}
                                                                    {!sentence && !log.failure_reason && (
                                                                        <span className="text-white/30">-</span>
                                                                    )}
                                                                </div>
                                                                {/* The row's onClick above is a mouse convenience only.
                                                                    This button is the real control: it was the ONLY way
                                                                    to reach the detail payload and the user agent, and a
                                                                    <tr onClick> is unreachable by keyboard and announces
                                                                    no expanded state. */}
                                                                {expandable && (
                                                                    <button
                                                                        type="button"
                                                                        onClick={(e) => { e.stopPropagation(); setExpandedId(expanded ? null : log.id); }}
                                                                        aria-expanded={expanded}
                                                                        /* Named only while the detail row exists. The row
                                                                         * is unmounted when collapsed, so an unconditional
                                                                         * aria-controls dangles on every closed entry in
                                                                         * the table — a reference to nothing, which is
                                                                         * worse than no reference. */
                                                                        aria-controls={expanded ? `audit-detail-${log.id}` : undefined}
                                                                        className="ml-1 p-1 rounded shrink-0 text-white/60 hover:text-white hover:bg-white/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
                                                                    >
                                                                        <span className="sr-only">
                                                                            {expanded ? 'Hide details' : 'Show details'} for {getEventLabel(log.event_type)} by {log.username || 'unknown user'} at {formatTimestamp(log.timestamp)}
                                                                        </span>
                                                                        <ChevronDown
                                                                            aria-hidden="true"
                                                                            className={`w-4 h-4 transition-transform ${expanded ? 'rotate-180' : ''}`}
                                                                        />
                                                                    </button>
                                                                )}
                                                            </div>
                                                        </td>
                                                    </tr>
                                                    {expanded && (
                                                        <tr key={`${log.id}-details`} className="bg-white/5">
                                                            <td colSpan={5} className="px-6 py-4" id={`audit-detail-${log.id}`}>
                                                                {changes.length > 3 && (
                                                                    <div className="mb-3">
                                                                        <p className="text-xs font-medium text-white/50 mb-1">What changed</p>
                                                                        <ul className="space-y-0.5 text-sm text-white/80">
                                                                            {changes.map(c => <li key={c}>{c}</li>)}
                                                                        </ul>
                                                                    </div>
                                                                )}
                                                                <dl className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-2 text-sm">
                                                                    {entries.map(([k, v]) => (
                                                                        <div key={k} className="flex gap-2">
                                                                            <dt className="text-white/50 shrink-0">{k}:</dt>
                                                                            <dd className="text-white/80 break-all">{v}</dd>
                                                                        </div>
                                                                    ))}
                                                                    {log.user_agent && (
                                                                        <div className="flex gap-2 md:col-span-2">
                                                                            <dt className="text-white/50 shrink-0">Browser:</dt>
                                                                            <dd className="text-white/60 break-all">{log.user_agent}</dd>
                                                                        </div>
                                                                    )}
                                                                </dl>
                                                            </td>
                                                        </tr>
                                                    )}
                                                </Fragment>
                                            );
                                        })}
                                    </tbody>
                                </table>
                            </div>

                            {/* Pagination */}
                            <div className="flex items-center justify-between px-6 py-4 border-t border-white/10 bg-white/5">
                                <div className="flex items-center gap-3 text-sm text-white/60">
                                    <label htmlFor={id('page-size')}>Showing</label>
                                    <select
                                        id={id('page-size')}
                                        value={pageSize}
                                        onChange={(e) => setPageSize(parseInt(e.target.value))}
                                        className="bg-white/10 text-white rounded-lg px-3 py-1.5 border border-white/20"
                                    >
                                        <option value="10" className="bg-slate-800">10</option>
                                        <option value="25" className="bg-slate-800">25</option>
                                        <option value="50" className="bg-slate-800">50</option>
                                    </select>
                                    <span>of {totalCount.toLocaleString()} entries</span>
                                </div>

                                <div className="flex items-center gap-2">
                                    <button
                                        onClick={() => setCurrentPage(1)}
                                        aria-label="First page"
                                        disabled={currentPage === 1}
                                        className="px-3 py-1.5 text-sm text-white/70 hover:text-white disabled:opacity-30 disabled:cursor-not-allowed"
                                    >
                                        First
                                    </button>
                                    <button
                                        onClick={() => setCurrentPage(p => Math.max(1, p - 1))}
                                        disabled={currentPage === 1}
                                        aria-label="Previous page"
                                        className="p-1.5 text-white/70 hover:text-white disabled:opacity-30 disabled:cursor-not-allowed"
                                    >
                                        <ChevronLeft className="w-5 h-5" aria-hidden="true" />
                                    </button>
                                    <span className="px-3 text-sm text-white/70">
                                        Page <span className="text-white font-medium">{currentPage}</span> of {totalPages}
                                    </span>
                                    <button
                                        onClick={() => setCurrentPage(p => Math.min(totalPages, p + 1))}
                                        disabled={currentPage === totalPages}
                                        aria-label="Next page"
                                        className="p-1.5 text-white/70 hover:text-white disabled:opacity-30 disabled:cursor-not-allowed"
                                    >
                                        <ChevronRight className="w-5 h-5" aria-hidden="true" />
                                    </button>
                                    <button
                                        onClick={() => setCurrentPage(totalPages)}
                                        aria-label="Last page"
                                        disabled={currentPage === totalPages}
                                        className="px-3 py-1.5 text-sm text-white/70 hover:text-white disabled:opacity-30 disabled:cursor-not-allowed"
                                    >
                                        Last
                                    </button>
                                </div>
                            </div>
                        </>
                    )}
                </div>

                {/* Compliance Footer */}
                <p className="text-xs text-white/40 flex items-center gap-2">
                    <Shield className="w-4 h-4" />
                    NIST 800-53 compliant · Tamper-detection hash chaining (AU-9) · Immutable retention
                </p>
            </div>
        </AccordionSection>
    );
}
