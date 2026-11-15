import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
    plugins: [react()],
    server: {
        host: '0.0.0.0',
        port: 5173,
        allowedHosts: true, // Allow any host (for custom domains)
        proxy: {
            '/api': {
                target: 'http://backend:8000',
                changeOrigin: true,
            },
        },
    },
    build: {
        outDir: 'dist',
        // No source maps in the served build: nothing uploads them, and public
        // maps hand out the full unminified source.
        sourcemap: false,
    },
})
