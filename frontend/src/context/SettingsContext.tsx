import React, { createContext, useContext, useState, useEffect } from 'react';
import { SystemSettings } from '../types';
import { api } from '../services/api';

interface SettingsContextType {
    settings: SystemSettings | null;
    isLoading: boolean;
    refreshSettings: () => Promise<void>;
}

const defaultSettings: SystemSettings = {
    id: 0,
    township_name: 'Your Municipality',
    logo_url: null,
    favicon_url: null,
    hero_text: 'How can we help?',
    primary_color: '#6366f1',
    modules: { research_portal: false, unlisted_reports: false, platform_feedback: false, resident_history: false },
    updated_at: null,
};

const SettingsContext = createContext<SettingsContextType | undefined>(undefined);

/** The icon index.html ships with, used until a town uploads its own. */
export const DEFAULT_FAVICON = '/pinpoint311_icon.png';

/**
 * Point the page's icon links at the town's favicon (Branding > Favicon).
 *
 * The upload was stored, served and returned in the public settings, but
 * nothing applied it: index.html hard-codes the Pinpoint icon, so every town's
 * browser tab and home-screen shortcut showed ours. Only a same-site path or
 * an https URL is used; anything else, or an empty setting, restores the default.
 */
export function applyFavicon(url: string | null | undefined, doc: Document = document): void {
    const value = (url || '').trim();
    const href = value.startsWith('/') && !value.startsWith('//') || value.startsWith('https://')
        ? value : DEFAULT_FAVICON;
    const ext = href.split('?')[0].split('.').pop()?.toLowerCase();
    const type = ext === 'svg' ? 'image/svg+xml' : ext === 'ico' ? 'image/x-icon'
        : ext === 'jpg' || ext === 'jpeg' ? 'image/jpeg' : 'image/png';
    for (const rel of ['icon', 'apple-touch-icon']) {
        let link = doc.head.querySelector<HTMLLinkElement>(`link[rel="${rel}"]`);
        if (!link) {
            link = doc.createElement('link');
            link.rel = rel;
            doc.head.appendChild(link);
        }
        if (link.getAttribute('href') !== href) link.setAttribute('href', href);
        if (rel === 'icon') link.type = type;
    }
}

export const SettingsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
    const [settings, setSettings] = useState<SystemSettings | null>(null);
    const [isLoading, setIsLoading] = useState(true);

    const refreshSettings = async () => {
        try {
            const data = await api.getSettings();
            setSettings(data);

            // Update document title
            document.title = `${data.township_name} | 311 Services`;

            // Update primary color CSS variable
            document.documentElement.style.setProperty('--primary', data.primary_color);

            applyFavicon(data.favicon_url);
        } catch {
            setSettings(defaultSettings);
        } finally {
            setIsLoading(false);
        }
    };

    useEffect(() => {
        refreshSettings();
    }, []);

    return (
        <SettingsContext.Provider value={{ settings, isLoading, refreshSettings }}>
            {children}
        </SettingsContext.Provider>
    );
};

export const useSettings = (): SettingsContextType => {
    const context = useContext(SettingsContext);
    if (!context) {
        throw new Error('useSettings must be used within SettingsProvider');
    }
    return context;
};

