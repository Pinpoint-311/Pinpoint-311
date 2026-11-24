import { boundaryPolygons } from './geo';
import type { MapRenderer, VectorStyle } from './types';

/**
 * Draw a boundary on any map provider: one polygon per shape, each with its
 * holes, through the renderer's own addPolygon. Falls back to a GeoJSON layer
 * for anything that has no polygon in it. One handle removes it all.
 */
export function drawBoundary(map: MapRenderer, geojson: unknown, style: VectorStyle): { remove(): void } {
    const shapes = boundaryPolygons(geojson);
    const handles: Array<{ remove(): void }> = shapes.length > 0
        ? shapes.map(paths => map.addPolygon({ paths, style }))
        : [map.addGeoJsonLayer({ data: geojson as object, style })];
    return {
        remove() {
            for (const h of handles) {
                try { h.remove(); } catch { /* the map is already gone */ }
            }
        },
    };
}
