import type { ReactNode } from 'react';
import { AlertTriangle, Home } from 'lucide-react';

/**
 * The resident portal's header: the brand button, the controls on the right,
 * and the non-emergency banner under them (above them on a phone).
 *
 * Shared by the town portal and the county front door, so a resident who goes
 * from one to the other meets the same page.
 */
interface SiteHeaderProps {
    /** Shown beside the logo. */
    name: string;
    logoUrl?: string | null;
    onHome: () => void;
    homeLabel?: string;
    navLabel?: string;
    /** The controls on the right (language, sign-in, links). */
    children?: ReactNode;
    /** The banner's sentence; the portal's English one when absent. */
    emergencyNotice?: ReactNode;
}

export default function SiteHeader({
    name, logoUrl, onHome, homeLabel = 'Go to home page', navLabel = 'Main navigation', children, emergencyNotice,
}: SiteHeaderProps) {
    return (
        /* Header Container - Reorders on mobile (banner first, then nav) */
        <div className="site-header flex flex-col-reverse md:flex-col sticky top-0 z-40">
            {/* Navigation - Clean Mobile Header */}
            <nav className="glass-sidebar py-3 md:py-4 px-4 md:px-6 flex items-center justify-between relative z-10" aria-label={navLabel}>
                <button
                    onClick={() => onHome()}
                    className="flex items-center gap-2 md:gap-3 hover:opacity-80 transition-opacity cursor-pointer"
                    aria-label={homeLabel}
                >
                    {logoUrl ? (
                        <img src={logoUrl} alt="Logo" className="h-8 md:h-10 w-auto" />
                    ) : (
                        <div className="w-8 h-8 md:w-10 md:h-10 rounded-xl bg-gradient-to-br from-primary-400 to-primary-600 flex items-center justify-center">
                            <Home className="w-4 h-4 md:w-6 md:h-6 text-white" />
                        </div>
                    )}
                    {/* A brand mark inside the home button, not a page heading.
                        As an <h1> it produced two level-one headings on every
                        view, and the button's own aria-label overrode it, so the
                        heading a screen-reader user reached said "Go to home page"
                        (WCAG 1.3.1 / 2.4.6). The page's single <h1> lives in
                        <main>, where it names the view. */}
                    <span className="text-lg md:text-xl font-semibold text-white hidden sm:block" data-no-translate>
                        {name}
                    </span>
                </button>

                <div className="flex items-center gap-2 md:gap-4">
                    {children}
                </div>
            </nav>

            {/* Persistent Non-Emergency Warning Banner */}
            <div className="bg-slate-900/95 backdrop-blur-sm">
                <div className="bg-gradient-to-r from-amber-500/30 via-orange-500/30 to-red-500/30 border-b border-amber-500/30">
                    <div className="max-w-6xl mx-auto px-4 py-2 flex items-center justify-center gap-2 text-center">
                        <AlertTriangle className="w-4 h-4 text-amber-400 flex-shrink-0" />
                        <p className="text-amber-200 text-sm">
                            {emergencyNotice ?? (
                                <><strong>Non-Emergency Only</strong> — For police, fire, or medical emergencies, call <strong className="text-white">911</strong></>
                            )}
                        </p>
                    </div>
                </div>
            </div>
        </div>
    );
}
