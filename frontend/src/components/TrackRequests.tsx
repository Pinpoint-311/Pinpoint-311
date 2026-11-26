import { useState, useEffect, useMemo, useRef } from 'react';
import { motion } from 'framer-motion';
import {
    MapPin,
    Clock,
    CheckCircle,
    AlertCircle,
    Search,
    MessageSquare,
    Send,
    Image,
    Calendar,
    ArrowLeft,
    Share2,
    Copy,
    Check,
    ExternalLink,
    User,
    Star,
    Users,
    UserCircle,
    Landmark,
} from 'lucide-react';
import { Card, Input, Button, Textarea, Chip, Select } from './ui';
import { humanize } from '../utils/humanize';
import { api } from '../services/api';
import { useAnnounce } from '../context/AccessibilityContext';
import { PublicServiceRequest, RequestComment, AuditLogEntry } from '../types';
import { TranslatedContent } from './TranslatedContent';
import { CommentCard, CommentEmptyState, CommentSkeleton } from './commentUI';
import RequestDetailMap from './RequestDetailMap';
import PhotoLightbox from './PhotoLightbox';
import { RawMapsConfig, mapProviderReady, resolveMapProviderConfig } from '../maps';
import { matchesSearch } from '../utils/searchMatch';
import { safeImageUrl } from '../utils/safeUrl';

type StatusFilter = 'all' | 'open' | 'in_progress' | 'closed';

interface TrackRequestsProps {
    initialRequestId?: string;
    selectedRequestId?: string | null;  // Parent-controlled: sync with hash (null = show list, string = show request)
    onRequestSelect?: (requestId: string | null) => void;  // Callback for when a request is selected/deselected
}

const STATUS_COLORS: Record<string, { bg: string; text: string; border: string; label: string; icon: React.ReactNode }> = {
    open: {
        bg: 'bg-gradient-to-r from-amber-500/20 to-yellow-500/20',
        text: 'text-amber-200',  // Was 300, now 200 for better contrast
        border: 'border-amber-500/30',
        label: "Open",
        icon: <AlertCircle className="w-4 h-4" />
    },
    in_progress: {
        bg: 'bg-gradient-to-r from-blue-500/20 to-cyan-500/20',
        text: 'text-blue-200',  // Was 300, now 200 for better contrast
        border: 'border-blue-500/30',
        label: "In Progress",
        icon: <Clock className="w-4 h-4" />
    },
    closed: {
        bg: 'bg-gradient-to-r from-emerald-500/20 to-green-500/20',
        text: 'text-emerald-200',  // Was 300, now 200 for better contrast
        border: 'border-emerald-500/30',
        label: "Resolved",
        icon: <CheckCircle className="w-4 h-4" />
    },
};

/* Static class literals, not interpolated ones.
 *
 * These tiles were built as `from-${color}-500/10` / `text-${color}-400`, and
 * Tailwind resolves class names by scanning the source text -- it never sees a
 * name that only exists at runtime, and there is no safelist in
 * tailwind.config.js. So none of those classes were ever generated: the tiles
 * rendered with no background, no border and white text, which is both a
 * missing visual affordance and the reason the counts had no colour coding to
 * distinguish them (WCAG 1.4.1, and a plain rendering bug). Written out in full
 * they exist in the stylesheet.
 */
const STAT_TILES = [
    {
        status: 'open',
        label: 'Open',
        mobileLabel: 'Open',
        tile: 'from-amber-500/10 to-amber-500/5 border-amber-500/20 hover:border-amber-500/40',
        count: 'text-amber-300',
    },
    {
        status: 'in_progress',
        label: 'In Progress',
        mobileLabel: 'In Prog',
        tile: 'from-blue-500/10 to-blue-500/5 border-blue-500/20 hover:border-blue-500/40',
        count: 'text-blue-300',
    },
    {
        status: 'closed',
        label: 'Resolved',
        mobileLabel: 'Done',
        tile: 'from-emerald-500/10 to-emerald-500/5 border-emerald-500/20 hover:border-emerald-500/40',
        count: 'text-emerald-300',
    },
] as const;

export default function TrackRequests({ initialRequestId, selectedRequestId, onRequestSelect }: TrackRequestsProps) {
    const statusColors = STATUS_COLORS;
    const announce = useAnnounce();
    const [requests, setRequests] = useState<PublicServiceRequest[]>([]);
    const [isLoading, setIsLoading] = useState(true);
    const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
    // Only a front door that merges several towns' lists tags rows with a
    // town (agency_name); on a town's own portal this stays empty and hidden.
    const [townFilter, setTownFilter] = useState('all');
    const [searchQuery, setSearchQuery] = useState('');
    const [selectedRequest, setSelectedRequest] = useState<PublicServiceRequest | null>(null);
    const [comments, setComments] = useState<RequestComment[]>([]);
    const [newComment, setNewComment] = useState('');
    const [isSubmittingComment, setIsSubmittingComment] = useState(false);
    // Why a post failed, in the resident's words. The moderation rejection is
    // written to be read by the person who typed the comment, and until now it
    // went to console.error -- so a rejected comment, a broken endpoint and a
    // dropped network request all looked the same from the outside: the button
    // stops spinning and nothing appears.
    const [commentError, setCommentError] = useState<string | null>(null);
    const [isLoadingComments, setIsLoadingComments] = useState(false);
    const [copied, setCopied] = useState(false);
    /* Separate from `copied`: two controls, two confirmations. Sharing one
     * state made the link button flash "copied" when the id was copied. */
    const [copiedId, setCopiedId] = useState(false);
    const [lightbox, setLightbox] = useState<{ url: string; alt: string } | null>(null);
    const [auditLog, setAuditLog] = useState<AuditLogEntry[]>([]);
    // The whole payload: this used to keep only the Google key and render a
    // hardcoded Google Maps Embed iframe, so a town on any other provider got no
    // map here at all.
    // Widened past RawMapsConfig for `township_boundary`: /gis/config has always
    // returned the town outline, and resolveMapProviderConfig deliberately does
    // not carry it (it is not a credential), so the field has to be read off the
    // raw payload the way StaffDashboard reads it.
    const [mapsRaw, setMapsRaw] = useState<
        (RawMapsConfig & { township_boundary?: object | null }) | null
    >(null);
    const mapConfig = useMemo(() => resolveMapProviderConfig(mapsRaw), [mapsRaw]);

    // Read "my requests" IDs from localStorage
    const myRequestIds = useMemo<Set<string>>(() => {
        try {
            const stored = JSON.parse(localStorage.getItem('my_requests') || '[]');
            return new Set(Array.isArray(stored) ? stored : []);
        } catch { return new Set(); }
    }, [requests]); // re-read when requests reload (after submission)

    // Load the town's map configuration on mount
    useEffect(() => {
        api.getMapsConfig().then(setMapsRaw).catch(() => { });
    }, []);

    useEffect(() => {
        loadRequests();
    }, []);

    /* Auto-load the report a tracking link points at.
     *
     * Falls back to fetching it directly when it is not in the loaded list. A
     * link is shared by the person who filed the report and by staff, and it
     * has to work for an unlisted report -- which by definition is not in the
     * public list -- and for one filed on a different device, where
     * localStorage knows nothing about it. Previously either case left the page
     * showing the list with no indication that the link had failed. */
    /* The list leaves photos out (media_urls is [] there, photo_count says how
     * many), so a request picked from it is shown at once and then replaced by
     * its full record. Every way of opening one -- a click, a shared link,
     * back/forward -- goes through here; a link used to show the list copy and
     * never the photos. */
    const showWithDetails = (request: PublicServiceRequest) => {
        setSelectedRequest(request);
        api.getPublicRequestDetail(request.service_request_id)
            .then(full => {
                setSelectedRequest(prev =>
                    prev && prev.service_request_id === full.service_request_id ? full : prev);
            })
            .catch(err => console.error('Failed to load full request details:', err));
    };

    useEffect(() => {
        if (!initialRequestId) return;
        const known = requests.find(r => r.service_request_id === initialRequestId);
        if (known) {
            if (!selectedRequest || selectedRequest.service_request_id !== known.service_request_id) {
                showWithDetails(known);
            }
            return;
        }
        if (isLoading) return;  // the list may still bring it in
        let cancelled = false;
        api.getPublicRequestDetail(initialRequestId)
            .then(r => {
                if (cancelled || !r) return;
                setRequests(prev => prev.some(p => p.service_request_id === r.service_request_id)
                    ? prev : [r, ...prev]);
                setSelectedRequest(r);
            })
            .catch(() => { /* genuinely not found, or deleted */ });
        return () => { cancelled = true; };
    }, [initialRequestId, requests, isLoading]);

    useEffect(() => {
        if (selectedRequest) {
            loadComments(selectedRequest.service_request_id);
            loadAuditLog(selectedRequest.service_request_id);
        }
    }, [selectedRequest?.service_request_id]);

    // The lightbox is opened from a button, so a keyboard user is inside it
    // the moment it appears -- Escape has to be a way back out, and closing
    // has to put focus back on the thumbnail that opened it rather than
    // dropping it to <body> and restarting Tab from the top of the page.
    const lightboxTrigger = useRef<HTMLElement | null>(null);
    const openLightbox = (url: string, alt: string) => {
        lightboxTrigger.current = document.activeElement instanceof HTMLElement
            ? document.activeElement : null;
        setLightbox({ url, alt });
    };
    const closeLightbox = () => {
        setLightbox(null);
        lightboxTrigger.current?.focus();
        lightboxTrigger.current = null;
    };
    useEffect(() => {
        if (!lightbox) return;
        const onKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape') closeLightbox();
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, [lightbox]);

    // Sync internal state with parent-controlled selectedRequestId (for back/forward navigation)
    useEffect(() => {
        if (selectedRequestId === null) {
            // Parent says to clear selection (user navigated back)
            setSelectedRequest(null);
        } else if (selectedRequestId && requests.length > 0) {
            // Parent says to select a specific request
            const request = requests.find(r => r.service_request_id === selectedRequestId);
            if (request && (!selectedRequest || selectedRequest.service_request_id !== selectedRequestId)) {
                showWithDetails(request);
            }
        }
    }, [selectedRequestId, requests]);

    const loadRequests = async () => {
        setIsLoading(true);
        try {
            // Always load all requests - filtering happens client-side
            const data = await api.getPublicRequests();

            /* The public list excludes reports the resident marked unlisted,
             * which is the whole point of the setting -- but it is also the
             * list this component searches for "my reports" and for the report
             * a tracking link points at. So a resident who filed an unlisted
             * report could not see it in their own list, and their own link did
             * nothing: the id was not in the array, `find` returned undefined,
             * and the component sat there.
             *
             * Unlisted means "not in the town's public listing", not "hidden
             * from the person who filed it". The by-id endpoint deliberately
             * does not filter on is_public for exactly this reason, so anything
             * of ours that is missing from the list is fetched directly and
             * merged in. */
            const mine: string[] = (() => {
                try {
                    const stored = JSON.parse(localStorage.getItem('my_requests') || '[]');
                    return Array.isArray(stored) ? stored : [];
                } catch { return []; }
            })();

            const present = new Set(data.map(r => r.service_request_id));
            const missing = mine.filter(id => !present.has(id));
            const fetched = missing.length
                ? (await Promise.all(missing.map(id =>
                    api.getPublicRequestDetail(id).catch(() => null))))
                    .filter((r): r is PublicServiceRequest => r !== null)
                : [];

            setRequests(fetched.length ? [...fetched, ...data] : data);
        } catch (err) {
            console.error('Failed to load requests:', err);
        } finally {
            setIsLoading(false);
        }
    };

    // The request whose comments and timeline are wanted now. Switching
    // quickly let the earlier request's answer land on the later one.
    const wantedRequestRef = useRef<string | null>(null);

    const loadComments = async (requestId: string) => {
        wantedRequestRef.current = requestId;
        setIsLoadingComments(true);
        try {
            const data = await api.getPublicComments(requestId);
            if (wantedRequestRef.current === requestId) setComments(data);
        } catch (err) {
            console.error('Failed to load comments:', err);
            if (wantedRequestRef.current === requestId) setComments([]);
        } finally {
            if (wantedRequestRef.current === requestId) setIsLoadingComments(false);
        }
    };

    const loadAuditLog = async (requestId: string) => {
        try {
            // The public endpoint, because this is the public tracker. The
            // staff one requires a session, so for a logged-out resident --
            // which is everybody following a tracking link -- it answered 401
            // and the timeline was permanently empty. It also redacts staff
            // usernames, which is the correct behaviour on a page anyone with
            // the link can open.
            const log = await api.getPublicAuditLog(requestId);
            if (wantedRequestRef.current === requestId) setAuditLog(log);
        } catch (err) {
            console.error('Failed to load audit log:', err);
            if (wantedRequestRef.current === requestId) setAuditLog([]);
        }
    };

    const handleAddComment = async () => {
        if (!selectedRequest || !newComment.trim()) return;

        setIsSubmittingComment(true);
        setCommentError(null);
        try {
            await api.addPublicComment(selectedRequest.service_request_id, newComment.trim());
            // Only cleared once it is actually saved. Clearing first loses
            // something somebody typed to a network blip, with no copy of it.
            setNewComment('');
            await loadComments(selectedRequest.service_request_id);
        } catch (err) {
            setCommentError(
                err instanceof Error && err.message
                    ? err.message
                    : "Your comment wasn't posted. Try again."
            );
        } finally {
            setIsSubmittingComment(false);
        }
    };

    const copyLink = async () => {
        if (!selectedRequest) return;
        // Use hash-based URL for sharing
        const url = `${window.location.origin}/#track/${selectedRequest.service_request_id}`;
        // Only claimed once it worked: the clipboard can be refused.
        try {
            await navigator.clipboard.writeText(url);
        } catch {
            announce("Couldn't copy the link", 'assertive');
            return;
        }
        setCopied(true);
        /* The button swaps to "Link Copied!" and swaps back two seconds later.
         * Nothing about that reaches a screen reader on its own -- the label
         * change is not a status message -- so copying was entirely silent
         * (WCAG 4.1.3). Routed through the app's single live region rather than
         * a new aria-live node of its own. */
        announce('Link copied to clipboard');
        setTimeout(() => setCopied(false), 2000);
    };

    /* The icon sits inside the line showing the reference id, immediately after
     * it, and copied the shareable URL instead -- so a resident reading a
     * reference number to somebody on the phone pasted a link. The button at the
     * top of the page already copies the link and still does; this one now
     * copies what it is next to. */
    const copyReferenceId = async () => {
        if (!selectedRequest) return;
        try {
            await navigator.clipboard.writeText(selectedRequest.service_request_id);
        } catch {
            announce("Couldn't copy the reference ID", 'assertive');
            return;
        }
        setCopiedId(true);
        announce('Reference ID copied to clipboard');
        setTimeout(() => setCopiedId(false), 2000);
    };

    const handleSelectRequest = (request: PublicServiceRequest) => {
        showWithDetails(request);
        // Notify parent of selection for hash update
        onRequestSelect?.(request.service_request_id);
        // Scroll to top of the page
        window.scrollTo({ top: 0, behavior: 'instant' });
    };

    const handleBackToList = () => {
        setSelectedRequest(null);
        // Notify parent to update hash back to track list
        onRequestSelect?.(null);
        // Scroll to top of the page
        window.scrollTo({ top: 0, behavior: 'instant' });
    };


    const towns = useMemo(
        () => [...new Set(requests.map(r => r.agency_name).filter((n): n is string => !!n))].sort(),
        [requests],
    );
    const townRequests = townFilter === 'all' ? requests : requests.filter(r => r.agency_name === townFilter);

    const filteredRequests = townRequests.filter((r) => {
        // Filter by status
        if (statusFilter !== 'all' && r.status !== statusFilter) return false;

        // Filter by search query
        if (!searchQuery) return true;
        // "17 Slayback Drive" finds "17 Slayback Dr": see utils/searchMatch.
        return matchesSearch(searchQuery, [r.service_request_id, r.service_name, r.address, r.description, r.agency_name]);
    });

    const formatDate = (dateString: string | null) => {
        if (!dateString) return '';
        return new Date(dateString).toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
            hour: 'numeric',
            minute: '2-digit',
        });
    };

    const formatShortDate = (dateString: string | null) => {
        if (!dateString) return '';
        return new Date(dateString).toLocaleDateString('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
        });
    };

    // Detail View
    if (selectedRequest) {
        const status = statusColors[selectedRequest.status] || statusColors.open;

        return (
            <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.3 }}
                className="min-h-screen"
            >
                {/* Back Button & Actions Bar */}
                <div className="flex items-center justify-between mb-8">
                    <button
                        onClick={handleBackToList}
                        className="btn-outline btn-outline-md group"
                    >
                        <ArrowLeft className="w-5 h-5 group-hover:-translate-x-1 transition-transform" />
                        <span className="font-medium">{"Back to all requests"}</span>
                    </button>

                    <button
                        onClick={copyLink}
                        className={`flex items-center gap-2 px-4 py-2 rounded-xl transition-all ${copied
                            ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                            : 'bg-white/10 hover:bg-white/20 text-white border border-white/10 hover:border-white/20'
                            }`}
                    >
                        {copied ? (
                            <>
                                <Check className="w-4 h-4" />
                                <span className="font-medium">Link copied</span>
                            </>
                        ) : (
                            <>
                                <Share2 className="w-4 h-4" />
                                <span className="font-medium">Share</span>
                            </>
                        )}
                    </button>
                </div>

                {/* Hero Header */}
                <div className={`relative overflow-hidden rounded-2xl ${status.bg} ${status.border} border p-8 mb-8`}>
                    <div className="absolute inset-0 bg-gradient-to-br from-white/5 to-transparent" />
                    <div className="relative">
                        <div className="flex flex-wrap items-center gap-4 mb-4">
                            <span className={`inline-flex items-center gap-2 px-4 py-2 rounded-full text-sm font-semibold ${status.bg} ${status.text} border ${status.border}`}>
                                {status.icon}
                                {status.label}
                            </span>
                            <span className="text-white/50 text-sm flex items-center gap-2">
                                <Calendar className="w-4 h-4" />
                                {formatDate(selectedRequest.requested_datetime)}
                            </span>
                        </div>

                        {/* Assignment Info */}
                        {(selectedRequest.assigned_department_name || selectedRequest.assigned_to) && (
                            <div className="flex flex-wrap items-center gap-3 mb-4">
                                {selectedRequest.assigned_department_name && (
                                    <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-primary-500/10 border border-primary-500/20 text-sm text-primary-300">
                                        <Users className="w-3.5 h-3.5" aria-hidden="true" />
                                        {selectedRequest.assigned_department_name}
                                    </span>
                                )}
                                {selectedRequest.assigned_to && (
                                    <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-blue-500/10 border border-blue-500/20 text-sm text-blue-300">
                                        <UserCircle className="w-3.5 h-3.5" aria-hidden="true" />
                                        Assigned to: {selectedRequest.assigned_to}
                                    </span>
                                )}
                            </div>
                        )}
                        <h1 className="break-words text-2xl sm:text-3xl font-bold text-white mb-3">
                            {selectedRequest.service_name}
                        </h1>
                        <p className="text-primary-300 font-mono text-sm inline-flex items-center gap-2 bg-white/5 px-3 py-1.5 rounded-lg">
                            {selectedRequest.service_request_id}
                            <button
                                onClick={copyReferenceId}
                                className="text-white/40 hover:text-white transition-colors rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-primary-300"
                                aria-label={`Copy reference ID ${selectedRequest.service_request_id}`}
                            >
                                {copiedId
                                    ? <Check className="w-3.5 h-3.5 text-emerald-300" aria-hidden="true" />
                                    : <Copy className="w-3.5 h-3.5" aria-hidden="true" />}
                            </button>
                        </p>
                    </div>
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                    {/* Location & Map */}
                    {selectedRequest.address && (
                        <Card className="overflow-hidden">
                            <div className="p-5">
                                <h3 className="font-semibold text-white mb-3 flex items-center gap-2">
                                    <div className="p-2 rounded-lg bg-primary-500/20">
                                        <MapPin className="w-5 h-5 text-primary-400" />
                                    </div>
                                    {"Location"}
                                </h3>
                                <p className="text-white/70">{selectedRequest.address}</p>
                            </div>

                            {selectedRequest.lat && selectedRequest.long && mapProviderReady(mapsRaw) && (
                                <div className="h-48 bg-white/5 border-t border-white/10">
                                    {/* The real map rather than a vendor iframe: it
                                        draws with whichever provider the town chose,
                                        and gets the same pin as every other map. */}
                                    <RequestDetailMap
                                        config={mapConfig}
                                        lat={selectedRequest.lat}
                                        lng={selectedRequest.long}
                                        mapLayers={[]}
                                        townshipBoundary={mapsRaw?.township_boundary}
                                    />
                                </div>
                            )}
                        </Card>
                    )}

                    {/* Timeline & Status */}
                    <Card className="p-5">
                        <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
                            <Clock className="w-5 h-5 text-white/50" />
                            {"Timeline & Status"}
                            {auditLog.length > 0 && (
                                <span className="ml-auto px-2 py-0.5 rounded-full text-xs bg-white/10 text-white/60">{auditLog.length} {"events"}</span>
                            )}
                        </h3>

                        {/* Full Audit Log Timeline */}
                        <div className="relative">
                            <div className="space-y-3">
                                {/* Always show submitted event first, even if not in audit log */}
                                {(() => {
                                    const hasSubmittedEvent = auditLog.some(e => e.action === 'submitted');
                                    const timelineEntries = hasSubmittedEvent ? auditLog : [
                                        {
                                            id: -1,
                                            service_request_id: 0,
                                            action: 'submitted',
                                            new_value: 'open',
                                            old_value: null,
                                            actor_type: 'resident',
                                            actor_name: 'Resident',
                                            created_at: selectedRequest.requested_datetime,
                                            extra_data: null
                                        } as AuditLogEntry,
                                        ...auditLog
                                    ];

                                    return timelineEntries.length > 0 ? (
                                        timelineEntries.map((entry, idx) => {
                                            let actionConfig: { color: string; text: string };

                                            if (entry.action === 'submitted') {
                                                actionConfig = { color: 'bg-emerald-500', text: "Request submitted" };
                                            } else if (entry.action === 'status_change') {
                                                const newStatus = entry.new_value || 'unknown';
                                                const oldStatus = entry.old_value || 'unknown';
                                                let statusText = '';

                                                if (newStatus === 'closed') {
                                                    const substatus = entry.extra_data?.substatus;
                                                    statusText = `Closed ${substatus === 'resolved' ? '- Resolved' : substatus === 'no_action' ? '- No Action Needed' : substatus === 'third_party' ? '- Third Party' : ''}`;
                                                } else if (newStatus === 'in_progress') {
                                                    statusText = oldStatus === 'closed' ? 'Reopened as In Progress' : oldStatus === 'open' ? 'Marked as In Progress' : `Status: ${humanize(oldStatus)} → In Progress`;
                                                } else if (newStatus === 'open') {
                                                    statusText = oldStatus === 'closed' ? 'Reopened' : oldStatus === 'in_progress' ? 'Reverted to Open' : 'Status set to Open';
                                                } else {
                                                    statusText = `Status: ${humanize(oldStatus)} → ${humanize(newStatus)}`;
                                                }

                                                actionConfig = {
                                                    color: newStatus === 'closed' ? 'bg-emerald-500' : newStatus === 'in_progress' ? 'bg-blue-500' : 'bg-purple-500',
                                                    text: statusText
                                                };
                                            } else if (entry.action === 'department_assigned') {
                                                actionConfig = { color: 'bg-purple-500', text: `${"Assigned to"} ${entry.new_value}` };
                                            } else if (entry.action === 'staff_assigned') {
                                                actionConfig = { color: 'bg-indigo-500', text: "Assigned to staff" };
                                            } else if (entry.action === 'comment_added') {
                                                actionConfig = { color: 'bg-teal-500', text: "Comment added" };
                                            } else {
                                                actionConfig = { color: 'bg-gray-500', text: humanize(entry.action) };
                                            }

                                            const isLast = idx === auditLog.length - 1;

                                            return (
                                                <div key={entry.id} className="relative flex items-start gap-3">
                                                    <div className={`w-3 h-3 rounded-full ${actionConfig.color} shadow-sm ${isLast ? 'ring-2 ring-white/30' : ''}`} />
                                                    <div className="flex-1 min-w-0 -mt-0.5">
                                                        <div className="flex items-center gap-2 flex-wrap">
                                                            <span className="text-white/90 text-sm font-medium">{actionConfig.text}</span>
                                                            <Chip tone={entry.actor_type === 'staff' ? 'accent' : 'info'}>
                                                                {entry.actor_type === 'staff' ? 'Staff' : 'Resident'}
                                                            </Chip>
                                                        </div>
                                                        <div className="text-white/40 text-xs mt-0.5">
                                                            {entry.created_at ? new Date(entry.created_at).toLocaleString() : 'No timestamp'}
                                                        </div>
                                                    </div>
                                                </div>
                                            );
                                        })
                                    ) : (
                                        <div className="relative flex items-start gap-3">
                                            <div className="w-3 h-3 rounded-full bg-emerald-500 shadow-sm ring-2 ring-white/30" />
                                            <div className="flex-1 min-w-0 -mt-0.5">
                                                <div className="flex items-center gap-2 flex-wrap">
                                                    <span className="text-white/90 text-sm font-medium">{"Request submitted"}</span>
                                                    <Chip tone="info">Resident</Chip>
                                                </div>
                                                <div className="text-white/40 text-xs mt-0.5">{new Date(selectedRequest.requested_datetime).toLocaleString()}</div>
                                            </div>
                                        </div>
                                    )
                                })()}
                            </div>
                        </div>

                        {/* Closed status box if applicable */}
                        {selectedRequest.status === 'closed' && (
                            <div className="mt-4 p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20">
                                <p className="text-emerald-300 font-medium flex items-center gap-2">
                                    <CheckCircle className="w-4 h-4" />
                                    {selectedRequest.closed_substatus === 'no_action' ? 'No Action Needed' :
                                        selectedRequest.closed_substatus === 'resolved' ? 'Issue Resolved' :
                                            selectedRequest.closed_substatus === 'third_party' ? 'Referred to Third Party' :
                                                'Closed'}
                                </p>
                                {selectedRequest.completion_message && (
                                    <p className="text-white/60 text-sm mt-2">{selectedRequest.completion_message}</p>
                                )}
                                {safeImageUrl(selectedRequest.completion_photo_url) && (
                                    /* A button opening the in-page lightbox, not an onClick on
                                       the <img>: an image with a click handler is invisible to
                                       the keyboard, and the lightbox is how every other photo
                                       on this page enlarges. */
                                    <button
                                        type="button"
                                        onClick={() => openLightbox(safeImageUrl(selectedRequest.completion_photo_url)!, 'Completion photo')}
                                        aria-label="View completion photo full size"
                                        className="block w-fit mt-3"
                                    >
                                        <img
                                            src={safeImageUrl(selectedRequest.completion_photo_url)!}
                                            alt="Completion photo"
                                            className="rounded-lg max-h-48 object-contain cursor-pointer hover:opacity-90 transition-opacity"
                                        />
                                    </button>
                                )}
                            </div>
                        )}
                    </Card>
                </div>

                {/* Photos the resident attached that are not here.
                    Held out of media_urls because the face and licence-plate
                    blur could not be completed, so no public surface renders
                    one -- which from the tracker looked exactly like the photo
                    having been lost. Rendered outside the block below because
                    the commonest case is a report whose ONLY photo is held, and
                    that block does not draw at all when media_urls is empty. */}
                {(selectedRequest.photos_pending_review || 0) > 0 && (
                    <div className="mt-6">
                        <Card className="p-4 border border-amber-500/30 bg-amber-500/5">
                            <h3 className="font-semibold text-amber-200 flex items-center gap-2 mb-2">
                                <Image className="w-5 h-5 text-amber-300" aria-hidden="true" />
                                {selectedRequest.photos_pending_review === 1
                                    ? '1 photo is waiting to be checked'
                                    : `${selectedRequest.photos_pending_review} photos are waiting to be checked`}
                            </h3>
                            <p className="text-sm text-amber-200/70">
                                Faces and plates couldn't be blurred automatically, so
                                {selectedRequest.photos_pending_review === 1 ? ' it is ' : ' they are '}
                                hidden until staff publish or delete {selectedRequest.photos_pending_review === 1 ? 'it' : 'them'}.
                                The report itself isn't held up.
                            </p>
                        </Card>
                    </div>
                )}

                {/* Photos if available */}
                {selectedRequest.media_urls && selectedRequest.media_urls.length > 0 && (
                    <div className="mt-6">
                        <Card className="p-4">
                            <h3 className="font-semibold text-white flex items-center gap-2 mb-4">
                                <Image className="w-5 h-5 text-primary-400" />
                                {"Submitted Photos"} ({selectedRequest.media_urls.length})
                            </h3>
                            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                                {selectedRequest.media_urls.map((url, index) => (
                                    <button
                                        key={index}
                                        type="button"
                                        onClick={() => openLightbox(url, `Submitted photo ${index + 1}`)}
                                        className="block group cursor-pointer text-left w-full"
                                        aria-label={`View submitted photo ${index + 1} full size`}
                                    >
                                        <div className="relative overflow-hidden rounded-xl aspect-square">
                                            <img
                                                src={url}
                                                alt={`Submitted photo ${index + 1}`}
                                                className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                                            />
                                            <div className="absolute inset-0 bg-black/0 group-hover:bg-black/20 transition-colors flex items-center justify-center opacity-0 group-hover:opacity-100">
                                                <ExternalLink className="w-8 h-8 text-white" />
                                            </div>
                                        </div>
                                    </button>
                                ))}
                            </div>
                        </Card>
                        {safeImageUrl(selectedRequest.completion_photo_url) && (
                            <Card className="overflow-hidden mt-4">
                                <div className="p-4 border-b border-white/10">
                                    <h3 className="font-semibold text-white flex items-center gap-2">
                                        <CheckCircle className="w-5 h-5 text-emerald-400" />
                                        {"Completion Photo"}
                                    </h3>
                                </div>
                                <a
                                    href={safeImageUrl(selectedRequest.completion_photo_url)!}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="block group"
                                >
                                    <div className="relative overflow-hidden">
                                        <img
                                            src={safeImageUrl(selectedRequest.completion_photo_url)!}
                                            alt="Completion photo"
                                            className="w-full max-h-64 object-cover transition-transform duration-300 group-hover:scale-105"
                                        />
                                    </div>
                                </a>
                            </Card>
                        )}
                    </div>
                )}

                {/* Description - Full Width */}
                <Card className="p-6 mt-6">
                    <h3 className="font-semibold text-white mb-4 flex items-center gap-2">
                        <div className="p-2 rounded-lg bg-white/10">
                            <ExternalLink className="w-5 h-5 text-white/70" />
                        </div>
                        {"Description"}
                    </h3>
                    <p className="text-white/80 text-lg leading-relaxed whitespace-pre-wrap">
                        <TranslatedContent
                            text={selectedRequest.description}
                            contentId={`desc_${selectedRequest.service_request_id}`}
                        />
                    </p>
                </Card>

                {/* Comments Section - Full Width */}
                <Card className="p-6 mt-6">
                    <h3 className="font-semibold text-white mb-6 flex items-center gap-2">
                        <div className="p-2 rounded-lg bg-primary-500/20">
                            <MessageSquare className="w-5 h-5 text-primary-400" />
                        </div>
                        {"Community Discussion"}
                        <span className="ml-auto text-sm font-normal text-white/40">
                            {comments.length} {comments.length !== 1 ? "comments" : "comment"}
                        </span>
                    </h3>

                    {/* Add Comment */}
                    <div className="mb-6 p-4 rounded-xl bg-white/5 border border-white/10">
                        <Textarea
                            // A placeholder is not an accessible name: it is
                            // gone the moment they start typing, and a screen
                            // reader landing here mid-form otherwise hears
                            // only "edit, blank".
                            aria-label="Add a comment to this request"
                            placeholder={"Share your thoughts or updates..."}
                            value={newComment}
                            onChange={(e) => {
                                setNewComment(e.target.value);
                                // The message described the last attempt. Once
                                // they start rewording it, it is stale advice.
                                if (commentError) setCommentError(null);
                            }}
                            rows={3}
                            className="mb-3 bg-transparent border-white/20 focus:border-primary-500"
                        />
                        {commentError && (
                            <div
                                role="alert"
                                className="mb-3 flex items-start gap-2 rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-200"
                            >
                                <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
                                <span>{commentError}</span>
                            </div>
                        )}
                        <div className="flex justify-end">
                            <Button
                                onClick={handleAddComment}
                                disabled={!newComment.trim() || isSubmittingComment}
                                size="sm"
                            >
                                <Send className="w-4 h-4 mr-2" />
                                {isSubmittingComment ? "Posting..." : "Post Comment"}
                            </Button>
                        </div>
                    </div>

                    {/* Comment List */}
                    {/* A scroll container whose children hold no focusable
                        controls cannot be scrolled by keyboard at all, so the
                        comments past the fold were unreachable without a mouse
                        (WCAG 2.1.1). tabIndex makes it a scrollable region the
                        keyboard can enter, and a region needs a name to be worth
                        landing on. The cap is in rem and bounded by the viewport
                        because a fixed 500px does not shrink at 200% zoom or at a
                        320px-wide viewport, which clipped the thread (1.4.4/1.4.10). */}
                    <div
                        tabIndex={0}
                        role="region"
                        aria-label="Comments"
                        className="space-y-4 max-h-[min(31rem,60vh)] overflow-y-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70 rounded-lg"
                    >
                        {isLoadingComments ? (
                            <CommentSkeleton rows={2} />
                        ) : comments.length === 0 ? (
                            <CommentEmptyState
                                title="No comments yet"
                                hint="Share an update about this request."
                            />
                        ) : (
                            comments.map((comment, index) => (
                                <motion.div
                                    key={comment.id}
                                    initial={{ opacity: 0, y: 10 }}
                                    animate={{ opacity: 1, y: 0 }}
                                    transition={{ delay: index * 0.05 }}
                                >
                                    <CommentCard comment={comment}>
                                        <TranslatedContent
                                            text={comment.content}
                                            contentId={`comment_${comment.id}`}
                                        />
                                    </CommentCard>
                                </motion.div>
                            ))
                        )}
                    </div>
                </Card>

                {/* Premium Photo Lightbox Modal */}
                {lightbox && <PhotoLightbox url={lightbox.url} alt={lightbox.alt} onClose={closeLightbox} />}
            </motion.div>
        );
    }

    // Split filtered requests into "mine" and "community"
    const myFilteredRequests = filteredRequests.filter(r => myRequestIds.has(r.service_request_id));
    const communityFilteredRequests = filteredRequests.filter(r => !myRequestIds.has(r.service_request_id));

    // Shared card renderer
    const renderRequestCard = (request: PublicServiceRequest, index: number, isMine: boolean) => {
        const status = statusColors[request.status] || statusColors.open;
        // The click handler lives on the Card, not the animation wrapper:
        // Card is what carries role="button", tabIndex and the Enter/Space
        // handler, so a handler on the outer div was mouse-only and the whole
        // list vanished from the tab order.
        // Everything the card shows has to be in this one string: role="button"
        // makes descendant content presentational, so a screen reader can no
        // longer reach the description, the photo count, or the request ID by
        // arrowing into the card -- and the ID is what the search box above
        // asks people to search by.
        const accessibleName = [
            request.service_name,
            request.address ? `at ${request.address}` : null,
            request.agency_name ? `handled by ${request.agency_name}` : null,
            `status ${status.label}`,
            request.requested_datetime ? `opened ${formatShortDate(request.requested_datetime)}` : null,
            isMine ? 'submitted by you' : null,
            request.description,
            (request.photo_count || 0) > 0
                ? `${request.photo_count} ${request.photo_count !== 1 ? 'photos' : 'photo'}`
                : null,
            `request ${request.service_request_id}`,
        ].filter(Boolean).join(', ');
        return (
            <motion.div
                key={request.service_request_id}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: Math.min(index * 0.01, 0.2) }}
                className="group"
            >
                <Card
                    onClick={() => handleSelectRequest(request)}
                    aria-label={accessibleName}
                    className={`p-4 sm:p-5 hover:ring-2 transition-all group-hover:bg-white/[0.03] ${
                    isMine
                        ? 'hover:ring-purple-500/50 border-purple-500/20'
                        : 'hover:ring-primary-500/50'
                }`}>
                    <div className="flex gap-3 sm:gap-5">
                        {(request.photo_count || 0) > 0 && (
                            <div className="w-14 h-14 sm:w-20 sm:h-20 flex-shrink-0 rounded-xl overflow-hidden bg-primary-500/20 flex flex-col items-center justify-center">
                                <Image className="w-6 h-6 sm:w-8 sm:h-8 text-primary-400" />
                                <span className="hidden sm:inline text-primary-300 text-xs mt-1">{request.photo_count} {request.photo_count !== 1 ? "photos" : "photo"}</span>
                            </div>
                        )}
                        <div className="flex-1 min-w-0">
                            <div className="flex flex-col items-start gap-2 sm:flex-row sm:justify-between sm:gap-4 mb-3">
                                <div className="min-w-0 w-full sm:w-auto sm:flex-1">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <h3 className="min-w-0 break-words font-semibold text-white text-lg sm:text-xl group-hover:text-primary-300 transition-colors">
                                            <TranslatedContent
                                                text={request.service_name}
                                                contentId={`service_${request.service_code}`}
                                            />
                                        </h3>
                                        {isMine && (
                                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-purple-500/20 text-purple-300 border border-purple-500/30 uppercase tracking-wider">
                                                <Star className="w-3 h-3" />
                                                Yours
                                            </span>
                                        )}
                                    </div>
                                    <p className="text-xs text-primary-400/70 font-mono mt-1">
                                        {request.service_request_id}
                                    </p>
                                </div>
                                <span className={`flex-shrink-0 inline-flex items-center gap-1.5 sm:gap-2 px-3 py-1.5 sm:px-4 sm:py-2 rounded-full text-xs sm:text-sm font-medium whitespace-nowrap ${status.bg} ${status.text} ${status.border} border`}>
                                    {status.icon}
                                    {status.label}
                                </span>
                            </div>
                            {request.address && (
                                <div className="flex items-center gap-2 text-white/60 mb-3">
                                    <MapPin className="w-4 h-4 flex-shrink-0" />
                                    <span className="truncate">{request.address}</span>
                                </div>
                            )}
                            {request.agency_name && towns.length > 1 && (
                                <div className="flex items-center gap-2 text-white/60 mb-3">
                                    <Landmark className="w-4 h-4 flex-shrink-0" />
                                    <span className="truncate">{request.agency_name}</span>
                                </div>
                            )}
                            <p className="text-white/50 line-clamp-2 mb-4">
                                <TranslatedContent
                                    text={request.description}
                                    contentId={`list_desc_${request.service_request_id}`}
                                />
                            </p>
                            <div className="flex items-center gap-4 text-sm text-white/40">
                                <span className="flex items-center gap-1.5">
                                    <Calendar className="w-4 h-4" />
                                    {formatShortDate(request.requested_datetime)}
                                </span>
                            </div>
                        </div>
                    </div>
                </Card>
            </motion.div>
        );
    };

    // List View
    return (
        <div className="min-h-screen">
            {/* Compact Header - Mobile Optimized */}
            <div className="mb-6">
                {/* The one <h1> for this view. The portal's header no longer
                    carries one, so without this the tracking list had no
                    level-one heading at all (WCAG 1.3.1 / 2.4.6). */}
                <h1 className="text-2xl md:text-3xl font-bold text-white mb-1">{"Track Requests"}</h1>
                <p className="text-white/60 text-sm md:text-lg">{"View the status of community-reported issues"}</p>
            </div>

            {/* Search - Full width on mobile */}
            <div className="mb-4">
                <div className="relative">
                    <Search className="absolute left-4 top-1/2 -translate-y-1/2 w-5 h-5 text-white/40" />
                    <Input
                        aria-label="Search requests by ID, category, or address"
                        placeholder={"Search by ID, category, or address..."}
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        className="pl-12 h-12 text-base"
                    />
                </div>
            </div>

            {/* Status Filter Tabs - Grid layout to fit all buttons */}
            <div className="mb-4">
                <div
                    role="group"
                    aria-label="Filter by status"
                    className="grid grid-cols-4 gap-1.5 md:flex md:gap-2 md:flex-wrap"
                >
                    {([
                        { key: 'all', label: 'All Requests', mobileLabel: 'All' },
                        { key: 'open', label: 'Open', mobileLabel: 'Open' },
                        { key: 'in_progress', label: 'In Progress', mobileLabel: 'In Prog' },
                        { key: 'closed', label: 'Resolved', mobileLabel: 'Done' },
                    ] as const).map(({ key, label, mobileLabel }) => {
                        const colors = statusColors[key as StatusFilter];
                        const isActive = statusFilter === key;
                        return (
                            <button
                                key={key}
                                onClick={() => setStatusFilter(key as StatusFilter)}
                                // Which filter is applied was conveyed by background
                                // colour only, and nothing in the accessible tree.
                                aria-pressed={isActive}
                                className={`px-2 md:px-4 py-2 rounded-lg md:rounded-xl text-xs md:text-sm font-medium transition-all text-center ${isActive
                                    ? key === 'all'
                                        ? 'bg-primary-500 text-white'
                                        : `${colors?.bg} ${colors?.text} ${colors?.border} border`
                                    : 'bg-white/5 text-white/60 hover:bg-white/10 border border-transparent'
                                    }`}
                            >
                                <span className="hidden md:inline">{label}</span>
                                <span className="md:hidden">{mobileLabel}</span>
                            </button>
                        );
                    })}
                </div>
            </div>

            {towns.length > 1 && (
                <div className="mb-4">
                    <Select
                        aria-label="Filter by town"
                        value={townFilter}
                        onChange={(e) => setTownFilter(e.target.value)}
                        className="text-base"
                        options={[
                            { value: 'all', label: `All towns (${requests.length})` },
                            ...towns.map(town => ({
                                value: town,
                                label: `${town} (${requests.filter(r => r.agency_name === town).length})`,
                            })),
                        ]}
                    />
                </div>
            )}

            {/* Stats Summary - Compact on mobile */}
            <div className="grid grid-cols-3 gap-2 md:gap-4 mb-6">
                {STAT_TILES.map(({ status, tile, count, label, mobileLabel }) => {
                    const isActive = statusFilter === status;
                    return (
                        <button
                            key={status}
                            onClick={() => setStatusFilter(status as StatusFilter)}
                            /* These are filters, and which one is on was shown by
                               colour alone -- nothing in the accessible tree said
                               so (WCAG 1.4.1, 4.1.2). aria-pressed is the right
                               state here because each tile toggles a view rather
                               than navigating. */
                            aria-pressed={isActive}
                            className={`p-2 md:p-4 rounded-xl md:rounded-2xl bg-gradient-to-br ${tile} border transition-all text-center group overflow-hidden ${isActive ? 'ring-2 ring-white/70' : ''}`}
                        >
                            <div className={`text-xl md:text-4xl font-bold ${count} group-hover:scale-110 transition-transform`}>
                                {townRequests.filter(r => r.status === status).length}
                            </div>
                            <div className="text-[10px] md:text-sm text-white/50 mt-1 truncate">
                                <span className="hidden md:inline">{label}</span>
                                <span className="md:hidden">{mobileLabel}</span>
                            </div>
                        </button>
                    );
                })}
            </div>

            {/* Request List */}
            {isLoading ? (
                <div className="flex justify-center py-16">
                    <div className="w-10 h-10 border-3 border-primary-500 border-t-transparent rounded-full animate-spin" />
                </div>
            ) : filteredRequests.length === 0 ? (
                <Card className="p-12">
                    <div className="text-center">
                        <AlertCircle className="w-16 h-16 mx-auto mb-4 text-white/20" />
                        <p className="text-white/50 text-lg">No requests found</p>
                        <p className="text-white/30 text-sm mt-1">Try adjusting your search or filters</p>
                    </div>
                </Card>
            ) : (
                <div className="space-y-6">
                    {/* Your Submissions Section */}
                    {myRequestIds.size > 0 && (
                        <div>
                            <div className="flex items-center gap-3 mb-4">
                                <div className="p-2 rounded-xl bg-gradient-to-br from-purple-500/20 to-indigo-500/20 border border-purple-500/20">
                                    <Star className="w-5 h-5 text-purple-400" />
                                </div>
                                <div>
                                    <h3 className="text-lg font-bold text-white">Your Submissions</h3>
                                    <p className="text-xs text-white/40">{myFilteredRequests.length} of {myRequestIds.size} matching filters</p>
                                </div>
                            </div>
                            {myFilteredRequests.length > 0 ? (
                                <div className="space-y-4 pl-0 md:pl-1">
                                    {myFilteredRequests.map((request, index) => renderRequestCard(request, index, true))}
                                </div>
                            ) : (
                                <div className="p-4 rounded-xl bg-white/5 border border-white/10 text-center">
                                    <p className="text-white/40 text-sm">No requests match these filters</p>
                                </div>
                            )}
                        </div>
                    )}

                    {/* Community Requests Section */}
                    {communityFilteredRequests.length > 0 && (
                        <div>
                            {myRequestIds.size > 0 && (
                                <div className="flex items-center gap-3 mb-4 pt-2">
                                    <div className="p-2 rounded-xl bg-white/5 border border-white/10">
                                        <User className="w-5 h-5 text-white/40" />
                                    </div>
                                    <h3 className="text-lg font-bold text-white/70">Community Requests</h3>
                                </div>
                            )}
                            <div className="space-y-4">
                                {communityFilteredRequests.map((request, index) => renderRequestCard(request, index, false))}
                            </div>
                        </div>
                    )}
                </div>
            )}

            {/* Premium Photo Lightbox Modal */}
            {lightbox && <PhotoLightbox url={lightbox.url} alt={lightbox.alt} onClose={closeLightbox} />}
        </div>
    );
}
