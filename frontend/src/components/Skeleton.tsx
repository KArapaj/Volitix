/**
 * Reusable skeleton loaders for loading states.
 * CSS shimmer animation defined in App.css.
 */

interface SkeletonProps {
  width?: string | number;
  height?: string | number;
  borderRadius?: string;
  className?: string;
}

export function Skeleton({ width = '100%', height = '1rem', borderRadius = '6px', className = '' }: SkeletonProps) {
  return (
    <div
      className={`skeleton ${className}`}
      style={{ width, height, borderRadius }}
      aria-hidden="true"
    />
  );
}

/** Skeleton for the stat card grid */
export function StatCardsSkeleton() {
  return (
    <div className="stat-cards-skeleton">
      <div className="stat-cards-grid">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="glass-card stat-card-skel">
            <Skeleton width={32} height={32} borderRadius="50%" />
            <Skeleton width="3rem" height="2rem" />
            <Skeleton width="5rem" height="0.85rem" />
          </div>
        ))}
      </div>
      <div className="skel-donut-row">
        <Skeleton width={180} height={180} borderRadius="50%" />
      </div>
    </div>
  );
}

/** Skeleton for the timeline section */
export function TimelineSkeleton() {
  return (
    <div className="glass-card timeline-skeleton">
      <Skeleton width="10rem" height="1.25rem" className="mb-sm" />
      <Skeleton width="100%" height="40px" borderRadius="8px" className="mb-sm" />
      <div className="timeline-skeleton-list">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} width="100%" height="2.25rem" borderRadius="6px" />
        ))}
      </div>
    </div>
  );
}

/** Skeleton for video player */
export function VideoPlayerSkeleton() {
  return (
    <div className="glass-card video-player-skeleton">
      <Skeleton width="100%" height="360px" borderRadius="0" />
      <div className="video-player-skeleton-footer">
        <Skeleton width="8rem" height="0.85rem" />
      </div>
    </div>
  );
}
