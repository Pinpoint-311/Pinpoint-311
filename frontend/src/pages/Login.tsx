import { useState, useEffect, useRef } from 'react';
import { motion } from 'framer-motion';
import { useNavigate, Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, Shield, LogIn, Sparkles } from 'lucide-react';
import { Button, Card } from '../components/ui';
import { useAuth } from '../context/AuthContext';
import { useSettings } from '../context/SettingsContext';
import { api } from '../services/api';

/** Remove sign-in credentials from the address bar without a navigation, so
 *  neither the back button nor a copied link carries them. */
function stripLoginParamsFromUrl() {
    const url = new URL(window.location.href);
    let changed = false;
    for (const key of ['login_code', 'token']) {
        if (url.searchParams.has(key)) {
            url.searchParams.delete(key);
            changed = true;
        }
    }
    if (changed) {
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    }
}


// The callback's own messages (backend app/api/auth.py). Anything else in
// ?error= is shown as the generic line.
const KNOWN_LOGIN_ERRORS = new Set([
    'Account is disabled. Contact an administrator.',
    'Account not found. Ask an administrator to add you.',
    'Email not provided by identity provider',
    'This account is linked to a different Microsoft account. Ask an administrator.',
    'Verify your email address with your sign-in provider first.',
    'That sign-in link has expired or was already used. Sign in again.',
    "Sign-in was canceled or didn't complete.",
]);

export default function Login() {
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const { setToken, isAuthenticated, user } = useAuth();
    const { settings } = useSettings();

    const [error, setError] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    const [authStatus, setAuthStatus] = useState<{ auth0_configured: boolean; provider?: string | null; provider_name?: string | null; message?: string } | null>(null);

    /* Page title — WCAG 2.4.2.
     *
     * The restore is conditional. SettingsContext writes the document title
     * asynchronously once settings arrive, so the value snapshotted at mount
     * can still be a pre-settings placeholder; restoring it unconditionally on
     * unmount overwrote the title the page being navigated TO had just set, and
     * the user landed on a correctly rendered page with the wrong name
     * announced. Only put the old title back if this effect's own title is
     * still the one in place. */
    useEffect(() => {
        const previousTitle = document.title;
        const ourTitle = `Staff Login | ${settings?.township_name || 'Municipality 311'}`;
        document.title = ourTitle;
        return () => {
            if (document.title === ourTitle) document.title = previousTitle;
        };
    }, [settings?.township_name]);

    // Check auth status on mount
    useEffect(() => {
        const checkAuth = async () => {
            try {
                const authRes = await fetch('/api/auth/status');
                const authData = await authRes.json();
                setAuthStatus(authData);
            } catch (err) {
                console.error('Failed to check auth status:', err);
            }
        };
        checkAuth();
    }, []);

    /* The SSO callback lands here with ?login_code=<single-use code>, never a
     * token. Strip it from the URL at once (it must not survive in history
     * even if the exchange fails), then trade it for the session token over
     * POST. The ref keeps a re-run of this effect -- StrictMode, or the stale
     * router location after replaceState -- from spending the code twice;
     * the second attempt would be refused anyway. A `?token=` from an old
     * link is stripped and ignored: a session is never taken from a URL. */
    const exchangeStarted = useRef(false);
    useEffect(() => {
        const loginCode = searchParams.get('login_code');
        const urlError = searchParams.get('error');

        if (loginCode || searchParams.has('token')) {
            stripLoginParamsFromUrl();
        }

        if (loginCode) {
            if (exchangeStarted.current) return;
            exchangeStarted.current = true;
            setIsLoading(true);
            api.exchangeLoginCode(loginCode)
                .then(({ access_token }) => setToken(access_token))
                .catch((err: Error) => {
                    setError(err?.message || 'Sign-in did not finish. Sign in again.');
                })
                .finally(() => setIsLoading(false));
        } else if (urlError) {
            // Keep the error in the URL so it's resilient to refreshes, 
            // and simply display it in the UI.
            // searchParams has already decoded it; decoding again threw on any
            // message containing a literal "%" and blanked the sign-in page.
            // Only messages this app sends are shown: anyone can put text in
            // the link, and the town's sign-in page would display it.
            setError(KNOWN_LOGIN_ERRORS.has(urlError) ? urlError : 'Sign-in did not finish. Sign in again.');
        }
    }, [searchParams, setToken]);

    // Redirect if already logged in
    useEffect(() => {
        if (isAuthenticated && user) {
            navigate(user.role === 'admin' ? '/admin' : '/staff');
        }
    }, [isAuthenticated, user, navigate]);

    const handleLogin = async () => {
        setError('');
        setIsLoading(true);

        try {
            // Get the identity provider login URL from backend
            const redirectUri = `${window.location.origin}/login`;
            const response = await fetch(`/api/auth/login?redirect_uri=${encodeURIComponent(redirectUri)}`);

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.detail || "Sign-in didn't start. Try again.");
            }

            const data = await response.json();

            // Redirect to the identity provider
            window.location.href = data.auth_url;
        } catch (err) {
            setError((err as Error).message || "Sign-in didn't start. Try again.");
            setIsLoading(false);
        }
    };

    return (
        <div className="min-h-screen flex items-center justify-center p-4">
            {/* Main content landmark */}
            <main id="main-content" className="w-full max-w-md">
                <motion.div
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                >
                    <Card className="p-8">
                        {/* Logo */}
                        <div className="text-center mb-8">
                            {settings?.logo_url ? (
                                <img
                                    src={settings.logo_url}
                                    alt={`${settings?.township_name || 'Municipality'} logo`}
                                    className="h-16 mx-auto mb-4"
                                />
                            ) : (
                                <div className="h-16 w-16 mx-auto mb-4 rounded-2xl bg-gradient-to-br from-indigo-400 to-indigo-600 flex items-center justify-center shadow-lg shadow-indigo-500/30">
                                    <svg width="36" height="36" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M12 2C8.13 2 5 5.13 5 9c0 5.25 7 13 7 13s7-7.75 7-13c0-3.87-3.13-7-7-7z" fill="white" opacity="0.95"/>
                                        <circle cx="12" cy="9" r="3" fill="url(#pinGrad)"/>
                                        <defs>
                                            <linearGradient id="pinGrad" x1="9" y1="6" x2="15" y2="12" gradientUnits="userSpaceOnUse">
                                                <stop stopColor="#818cf8"/>
                                                <stop offset="1" stopColor="#4f46e5"/>
                                            </linearGradient>
                                        </defs>
                                    </svg>
                                </div>
                            )}
                            <h1 className="text-2xl font-bold text-white" data-no-translate>
                                {settings?.township_name || 'Municipality 311'}
                            </h1>
                            <p className="text-white/50 mt-2">Staff Access Portal</p>
                        </div>

                        {/* Global Error Message */}
                        {error && (
                            <motion.div
                                initial={{ opacity: 0, y: -10 }}
                                animate={{ opacity: 1, y: 0 }}
                                className="flex items-center gap-3 p-4 rounded-xl bg-red-500/20 border border-red-500/30 text-red-300 mb-6"
                                role="alert"
                                aria-live="assertive"
                            >
                                <AlertCircle className="w-5 h-5 flex-shrink-0" aria-hidden="true" />
                                <span className="text-sm">{error}</span>
                            </motion.div>
                        )}

                        {authStatus && !authStatus.auth0_configured ? (
                            <div className="space-y-4">
                                <div className="bg-primary-500/10 border border-primary-500/30 rounded-xl p-5 text-center">
                                    <Sparkles className="w-6 h-6 mx-auto mb-2 text-primary-300" aria-hidden="true" />
                                    <p className="text-primary-300 font-semibold text-lg">Welcome to Pinpoint 311</p>
                                    <p className="text-white/50 text-sm mt-2">
                                        Ready for setup. Open the Admin Console to configure your town.
                                    </p>
                                </div>
                                <a
                                    href="/api/auth/bootstrap/auto"
                                    className="flex items-center justify-center gap-2 w-full px-6 py-3 rounded-xl font-medium text-white bg-gradient-to-r from-indigo-600 to-indigo-500 hover:from-indigo-500 hover:to-indigo-400 transition-all shadow-lg shadow-indigo-500/20"
                                >
                                    <Shield className="w-5 h-5" />
                                    Enter Admin Console
                                </a>
                                <p className="text-white/30 text-xs text-center">
                                    Available only during initial setup
                                </p>
                            </div>
                        ) : (
                            <>
                                {/* SSO Login Button */}
                                <div className="space-y-4">
                                    <Button
                                        size="lg"
                                        className="w-full"
                                        onClick={handleLogin}
                                        disabled={isLoading}
                                        isLoading={isLoading}
                                        leftIcon={<LogIn className="w-5 h-5" />}
                                        aria-label={isLoading ? 'Signing in' : 'Sign in with your organization account'}
                                    >
                                        Sign In with SSO
                                    </Button>

                                    <div className="flex items-center justify-center gap-2 text-white/40 text-sm">
                                        <Shield className="w-4 h-4" />
                                        <span>Secured by {authStatus?.provider_name || 'SSO'} with MFA</span>
                                    </div>
                                </div>
                            </>
                        )}

                        {/* Footer */}
                        <div className="mt-8 pt-6 border-t border-white/10 text-center">
                            <p className="text-sm text-white/40">
                                Authorized users only. Ask an administrator for access.
                            </p>
                            <Link
                                to="/"
                                /* primary-200 (#c7d2fe), not primary-400 (#a5b4fc):
                                 * 6.8:1 rather than 5.9:1 against the glass card, and
                                 * it keeps the one route back to the public portal
                                 * legible for the low-vision reader this page is
                                 * hardest for (1.4.3). */
                                className="inline-block mt-4 text-sm text-primary-200 hover:text-white transition-colors"
                            >
                                <span aria-hidden="true">←</span> Back to public portal
                            </Link>
                            <p className="text-white/20 text-xs mt-4">
                                Powered by{' '}
                                <a
                                    href="https://pinpoint311.org"
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    /* The /50 alpha composited to 2.44:1 against the
                                     * card — a link rendered barely above the
                                     * background it sits on. Solid primary-200 is
                                     * 6.8:1 (1.4.3). */
                                    className="brand-link text-primary-200 hover:text-white transition-colors inline-flex items-center gap-1"
                                    data-no-translate
                                >
                                    Pinpoint 311
                                </a>
                                {' '}— Free &amp; Open Source
                            </p>
                        </div>
                    </Card>
                </motion.div>
            </main>
        </div>
    );
}

