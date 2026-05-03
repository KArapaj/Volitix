/**
 * Video history page — lists all previously uploaded videos.
 * Click a card to navigate back to dashboard with that video's results.
 */
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getAllVideos, deleteVideo } from '../services/api';
import type { Video } from '../services/api';
import { Skeleton } from '../components/Skeleton';
import './HistoryPage.css';

function formatBytes(bytes: number | null): string {
  if (bytes == null) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(seconds: number | null): string {
  if (seconds == null) return '—';
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

export function HistoryPage() {
  const { data: videos = [], isLoading: loading, error: queryError } = useQuery<Video[], Error>({
    queryKey: ['all-videos'],
    queryFn: getAllVideos,
    staleTime: 30 * 1000, // 30s — video list can change more frequently than analytics
  });
  const error = queryError ? queryError.message : null;
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const handleVideoClick = (video: Video) => {
    // Navigate to the interactive dashboard for this video
    navigate('/', { state: { video_id: video.id, filename: video.filename } });
  };

  const handleOpenReport = (e: React.MouseEvent, videoId: number) => {
    e.stopPropagation();
    window.open(`/report/${videoId}`, '_blank');
  };

  const handleDelete = async (e: React.MouseEvent, videoId: number) => {
    e.stopPropagation();
    if (!window.confirm('Delete this video and all its analytics? This cannot be undone.')) return;
    setDeletingId(videoId);
    try {
      await deleteVideo(videoId);
      queryClient.invalidateQueries({ queryKey: ['all-videos'] });
    } catch {
      alert('Failed to delete video. Please try again.');
    } finally {
      setDeletingId(null);
    }
  };

  const MAX_VIDEOS = 5;
  const slotsFull = !loading && videos.length >= MAX_VIDEOS;

  return (
    <div className="history-page page-transition">
      {/* ── Top Nav ── */}
      <div className="history-topnav">
        <div className="history-topnav-left">
          <button type="button" className="nav-logo-btn" onClick={() => navigate('/')}>
            <img src="/logo.png" alt="VOLITIX" className="history-nav-icon" />
          </button>
          <span className="history-nav-wordmark">VOLITIX</span>
        </div>
        <button type="button" className="history-back-btn" onClick={() => navigate('/')}>
          ← Dashboard
        </button>
      </div>

      <div className="history-header">
        <div>
          <div className="history-page-label">
            <span className="history-page-label-dot" />
            Video History
          </div>
          <h1>Your Matches</h1>
          <p className="history-subtitle">Browse your previously analyzed game footage</p>
        </div>
        {!loading && (
          <div className={`history-slots${slotsFull ? ' history-slots--full' : ''}`}>
            <span className="history-slots-count">{videos.length} / {MAX_VIDEOS}</span>
            <span className="history-slots-label">{slotsFull ? 'Oldest auto-removed on next upload' : 'slots used'}</span>
          </div>
        )}
      </div>

      {loading && (
        <div className="history-loading">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} width="100%" height="72px" borderRadius="12px" />
          ))}
        </div>
      )}

      {error && (
        <div className="stats-error">
          <p>Error: {error}</p>
        </div>
      )}

      {!loading && !error && videos.length === 0 && (
        <div className="history-empty">
          <div className="history-empty-icon">📂</div>
          <p>No videos analyzed yet.</p>
          <button
            type="button"
            className="new-upload-btn history-first-upload-btn"
            onClick={() => navigate('/')}
          >
            Upload Your First Video
          </button>
        </div>
      )}

      {!loading && !error && videos.length > 0 && (
        <div className="history-grid">
          {videos.map(video => (
            <div key={video.id} className="history-card">
              {/* Main clickable area → interactive dashboard */}
              <button
                type="button"
                className="history-card-main"
                onClick={() => handleVideoClick(video)}
                title="Open in dashboard"
              >
                <div className="history-card-icon">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="22" height="22">
                    <polygon points="23 7 16 12 23 17 23 7" />
                    <rect x="1" y="5" width="15" height="14" rx="2" />
                  </svg>
                </div>
                <div className="history-card-body">
                  <div className="history-card-name">{video.filename}</div>
                  <div className="history-card-meta">
                    <span>⏱ {formatDuration(video.duration)}</span>
                    <span>📐 {video.width && video.height ? `${video.width}×${video.height}` : '—'}</span>
                    <span>💾 {formatBytes(video.file_size)}</span>
                  </div>
                </div>
                <div className="history-card-arrow">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="18" height="18">
                    <polyline points="9 18 15 12 9 6" />
                  </svg>
                </div>
              </button>

              {/* Open report (read-only, new tab) */}
              <button
                type="button"
                className="history-card-report"
                onClick={e => handleOpenReport(e, video.id)}
                title="Open full report"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <polyline points="14 2 14 8 20 8" />
                  <line x1="16" y1="13" x2="8" y2="13" />
                  <line x1="16" y1="17" x2="8" y2="17" />
                  <polyline points="10 9 9 9 8 9" />
                </svg>
              </button>

              {/* Delete */}
              <button
                type="button"
                className="history-card-delete"
                onClick={e => handleDelete(e, video.id)}
                disabled={deletingId === video.id}
                title="Delete video"
              >
                {deletingId === video.id ? '…' : (
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" width="16" height="16">
                    <polyline points="3 6 5 6 21 6" />
                    <path d="M19 6l-1 14H6L5 6" />
                    <path d="M10 11v6M14 11v6" />
                    <path d="M9 6V4h6v2" />
                  </svg>
                )}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
