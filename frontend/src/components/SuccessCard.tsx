import type { ReactNode, Ref } from 'react';
import { motion } from 'framer-motion';
import { CheckCircle2 } from 'lucide-react';

/** The look of the confirmation screen's main action ("Track this request"),
 *  for a <button> on the portal and an <a> on the county front door. */
export const SUCCESS_ACTION_CLASS = `w-full inline-flex items-center justify-center gap-2.5 rounded-2xl px-6 py-4 font-semibold text-white
                                                       bg-gradient-to-r from-primary-500 to-primary-600 hover:from-primary-400 hover:to-primary-500
                                                       border border-white/15 shadow-[0_10px_35px_rgba(59,130,246,0.35)]
                                                       transition-all hover:shadow-[0_14px_45px_rgba(59,130,246,0.45)] hover:-translate-y-0.5
                                                       focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70`;

interface SuccessCardProps {
    /** The step's one <h1>; the caller moves focus to it. */
    headingRef?: Ref<HTMLHeadingElement>;
    title: ReactNode;
    message: ReactNode;
    requestId?: string | null;
    idLabel?: string;
    /** Notes under the reference number (photos held back, the town's notice). */
    children?: ReactNode;
}

/**
 * The top of the "Request submitted" screen: the check mark, the heading, the
 * thank-you line and the reference number. The actions under it stay with the
 * caller. Shared by the town portal and the county front door.
 */
export default function SuccessCard({ headingRef, title, message, requestId, idLabel = 'Request ID: ', children }: SuccessCardProps) {
    return (
        <>
            <motion.div
                initial={{ scale: 0 }}
                animate={{ scale: 1 }}
                transition={{ type: 'spring', delay: 0.2 }}
                className="w-24 h-24 mx-auto rounded-full bg-green-500/20 border border-green-500/30 flex items-center justify-center glow-effect"
                style={{ boxShadow: '0 0 60px rgba(34, 197, 94, 0.4)' }}
            >
                <CheckCircle2 className="w-12 h-12 text-green-400" />
            </motion.div>

            <div className="space-y-4">
                <h1
                    ref={headingRef}
                    tabIndex={-1}
                    className="text-3xl font-bold text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-white/70 rounded-lg"
                >
                    {title}
                </h1>
                <p className="text-white/60">
                    {message}
                </p>
                {requestId && (
                    <div className="inline-block px-4 py-2 rounded-lg bg-white/10 border border-white/20">
                        <span className="text-white/50 text-sm">{idLabel}</span>
                        <span className="font-mono text-white font-medium">{requestId}</span>
                    </div>
                )}
                {children}
            </div>
        </>
    );
}
