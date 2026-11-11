import React from 'react';
import ReactDOM from 'react-dom/client';
import { MotionConfig } from 'framer-motion';
// The portal's own fonts and styles, bundled (see src/main.tsx).
import '@fontsource/inter/300.css';
import '@fontsource/inter/400.css';
import '@fontsource/inter/500.css';
import '@fontsource/inter/600.css';
import '@fontsource/inter/700.css';
import '../index.css';
import { AccessibilityProvider } from '../context/AccessibilityContext';
import { TranslationProvider } from '../context/TranslationContext';
import SkipLink from '../components/SkipLink';
import FrontDoor from './FrontDoor';

// Only the providers the shared components read: the announcer (maps,
// photos) and the language the community map's popups are written in.
ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode>
        <MotionConfig reducedMotion="user">
            <SkipLink />
            <AccessibilityProvider>
                <TranslationProvider>
                    <FrontDoor path={window.location.pathname} />
                </TranslationProvider>
            </AccessibilityProvider>
        </MotionConfig>
    </React.StrictMode>,
);
