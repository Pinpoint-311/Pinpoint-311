import { Card } from './ui';
import { categoryIconFor } from './categoryIcons';

/** The resident portal's category grid: two across on a phone, up to four wide.
 *
 * Two across on a phone. One across, every category was a card about 250 px
 * tall, and the eighth sat four screens down: most residents report from a
 * phone, and most of them had to scroll past six categories to find theirs. */
export const CATEGORY_GRID_CLASS = 'grid grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 sm:gap-4';

interface CategoryCardProps {
    name: string;
    description?: string | null;
    /** A stored icon name (components/categoryIcons); unknown or empty gets the default. */
    icon?: string | null;
    onSelect: () => void;
}

/** One category to pick, as the resident portal draws it. Shared with the county front door. */
export default function CategoryCard({ name, description, icon, onSelect }: CategoryCardProps) {
    const Icon = categoryIconFor(icon);
    return (
        <Card
            hover
            onClick={onSelect}
            className="h-full !p-4 sm:!p-6"
        >
            <div className="flex flex-col items-center text-center space-y-2 sm:space-y-3">
                <div className="w-12 h-12 sm:w-16 sm:h-16 rounded-2xl bg-gradient-to-br from-primary-500/30 to-primary-600/30 flex items-center justify-center text-primary-300">
                    <Icon className="w-6 h-6 sm:w-8 sm:h-8" />
                </div>
                <h3 className="font-semibold text-white text-[15px] sm:text-base leading-snug text-balance">
                    {name}
                </h3>
                <p className="text-xs sm:text-sm text-white/50 line-clamp-2">
                    {description}
                </p>
            </div>
        </Card>
    );
}

/** The grid's placeholder while categories load. */
export function CategoryGridSkeleton({ label = 'Loading services', text = 'Loading service categories...' }: { label?: string; text?: string }) {
    return (
        <div className={CATEGORY_GRID_CLASS} role="status" aria-label={label}>
            {Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="rounded-2xl border border-white/10 bg-white/5 p-4 sm:p-6 animate-pulse">
                    <div className="w-12 h-12 rounded-xl bg-white/10 mb-4" />
                    <div className="h-4 bg-white/10 rounded w-3/4 mb-2" />
                    <div className="h-3 bg-white/[.06] rounded w-full mb-1" />
                    <div className="h-3 bg-white/[.06] rounded w-2/3" />
                </div>
            ))}
            <span className="sr-only">{text}</span>
        </div>
    );
}
