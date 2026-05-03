import { useState, useRef, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ProcessingStatus } from './components/ProcessingStatus';
import { ActionStatsTable } from './components/ActionStatsTable';
import { ActionTimeline } from './components/ActionTimeline';
import { VideoPlayer } from './components/VideoPlayer';
import { RallyEventTable } from './components/RallyEventTable';
import { VoliChat } from './components/VoliChat';
import { ErrorBoundary } from './components/ErrorBoundary';
import { VideoUploader } from './components/VideoUploader';
import VolleyballThreeJS from './components/Volleyball3D_ThreeJS';
import LandingPage from './components/LandingPage';
import type { VideoPlayerHandle } from './components/VideoPlayer';
import { getVideoUrl, getVideo } from './services/api';
import type { UploadResponse } from './services/api';
import './App.css';
import './Results.css';

type AppState = 'upload' | 'processing' | 'results' | 'error';

/** Threshold (%) at which we start prefetching result queries. */
const PREFETCH_THRESHOLD = 85;

function App() {
  const [appState, setAppState] = useState<AppState>('upload');
  const [uploadData, setUploadData] = useState<UploadResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statsVersion, setStatsVersion] = useState(0);
  const [jobProgress, setJobProgress] = useState(0);
  const [jobStatus, setJobStatus] = useState<'pending' | 'processing' | 'completed' | 'failed'>('pending');
  const [showUploadModal, setShowUploadModal] = useState(false);

  const triggerRefresh = () => {
    setStatsVersion(v => v + 1);
  };
  const videoPlayerRef = useRef<VideoPlayerHandle>(null);
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const prefetchedRef = useRef(false);

  // On mount: restore results view from ?video=ID in URL (survives page reload)
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const vid = params.get('video');
    if (vid) {
      const videoId = parseInt(vid, 10);
      if (!isNaN(videoId)) {
        getVideo(videoId)
          .then(video => {
            setUploadData({ video_id: video.id, job_id: 0, filename: video.filename, status: 'completed' });
            setAppState('results');
          })
          .catch(() => {
            // Video no longer exists — clear the stale URL and show landing page
            navigate('/', { replace: true });
          });
        return;
      }
    }
    // When navigating here from the history page, jump straight into results view
    const state = location.state as { video_id?: number; job_id?: number; filename?: string } | null;
    if (state?.video_id) {
      setUploadData({ video_id: state.video_id, job_id: state.job_id ?? 0, filename: state.filename ?? '', status: 'completed' });
      setAppState('results');
      navigate(`?video=${state.video_id}`, { replace: true });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Fetch video URL via TanStack Query when in results state
  const videoId = uploadData?.video_id;
  const { data: videoUrlData } = useQuery({
    queryKey: ['video-url', videoId],
    queryFn: () => getVideoUrl(videoId!),
    enabled: appState === 'results' && videoId != null,
  });
  const videoUrl = videoUrlData?.video_url ?? null;
  const handleUploadComplete = (response: UploadResponse) => {
    setShowUploadModal(false);
    setUploadData(response);
    prefetchedRef.current = false;
    setAppState('processing');
    navigate(`?video=${response.video_id}`, { replace: true });
  };

  const handleProcessingComplete = () => {
    setAppState('results');
    if (uploadData?.video_id) navigate(`?video=${uploadData.video_id}`, { replace: true });
  };

  const handleProcessingError = (error: string) => {
    setErrorMessage(error);
    setAppState('error');
  };

  const handleReset = () => {
    setAppState('upload');
    setUploadData(null);
    setErrorMessage(null);
    setJobProgress(0);
    setJobStatus('pending');
    prefetchedRef.current = false;
    navigate('/', { replace: true });
  };

  const handleSeek = (timestamp: number) => {
    videoPlayerRef.current?.seekTo(timestamp);
  };

  /** Prefetch only the video URL early — analytics endpoints return 404 until the
   *  worker finishes creating the VideoAnalytics record, so they must NOT be prefetched
   *  before completion (cached 404s would persist on the results page). */
  const prefetchResults = (vid: number) => {
    if (prefetchedRef.current) return;
    prefetchedRef.current = true;
    queryClient.prefetchQuery({ queryKey: ['video-url', vid], queryFn: () => getVideoUrl(vid) });
  };

  const handleProgress = (progress: number, status: 'pending' | 'processing' | 'completed' | 'failed') => {
    setJobProgress(progress);
    setJobStatus(status);
    // Pre-warm the video URL when processing is nearly done
    if (progress >= PREFETCH_THRESHOLD && videoId != null) {
      prefetchResults(videoId);
    }
  };

  return (
    <div className="app">
      {/* Processing screen lives OUTSIDE app-main so app-main's padding/max-width
          and the page-transition transform never affect position:fixed children */}
      {appState === 'processing' && uploadData && (
        <section className="processing-page">
          <div className="processing-page-content">
            <VolleyballThreeJS mode="spin" size={120} />
            <h2 className="processing-page-heading">Processing your video...</h2>
            <div className="processing-page-bar-track">
              <div
                className="processing-page-bar-fill"
                style={{ '--progress': `${jobProgress}%` } as React.CSSProperties}
              />
            </div>
            <span className="processing-page-status">
              {jobStatus === 'pending' && 'Getting ready\u2026'}
              {jobStatus === 'processing' && jobProgress <= 30 && 'Analyzing game state\u2026'}
              {jobStatus === 'processing' && jobProgress > 30 && 'Detecting actions\u2026'}
              {jobStatus === 'completed' && 'Done!'}
              {' '}{jobStatus !== 'pending' ? `${jobProgress}%` : ''}
            </span>
            <span className="processing-page-filename">{uploadData.filename}</span>
          </div>

          {/* Hidden polling component */}
          <ProcessingStatus
            jobId={uploadData.job_id}
            onComplete={handleProcessingComplete}
            onError={handleProcessingError}
            onProgress={handleProgress}
          />
        </section>
      )}

      {/* Upload modal overlay — shows on top of landing page */}
      {showUploadModal && appState === 'upload' && (
        <div
          className="landing-upload-overlay"
          onClick={(e) => { if (e.target === e.currentTarget) setShowUploadModal(false); }}
        >
          <div className="landing-upload-modal">
            <button
              type="button"
              className="landing-upload-modal-close"
              onClick={() => setShowUploadModal(false)}
              aria-label="Close"
            >
              &#10005;
            </button>
            <h2 className="landing-upload-modal-title">Upload match footage</h2>
            <VideoUploader onUploadComplete={handleUploadComplete} />
          </div>
        </div>
      )}

      <main className="app-main">
        {appState === 'upload' && (
          <LandingPage onUploadClick={() => setShowUploadModal(true)} />
        )}

        {appState === 'results' && uploadData && (
          <section className="results-section page-transition">
            <div className="results-header">
              <div className="results-header-brand">
                <button type="button" className="nav-logo-btn" onClick={handleReset}>
                  <img src="/logo.png" alt="VOLITIX" className="results-nav-icon" />
                </button>
                <span className="results-nav-wordmark">VOLITIX</span>
                <span className="results-header-divider" aria-hidden="true" />
                <span className="results-header-filename">{uploadData.filename}</span>
              </div>
              <div className="results-header-actions">
                <button type="button" className="new-upload-btn" onClick={handleReset}>
                  + New Video
                </button>
              </div>
            </div>
            <div className="results-dashboard">
              <div className="analytics-panel">
                <ErrorBoundary>
                  <ActionStatsTable videoId={uploadData.video_id} refreshTrigger={statsVersion} uiMode="advanced" />
                </ErrorBoundary>
                <ErrorBoundary>
                  <ActionTimeline videoId={uploadData.video_id} onSeek={handleSeek} onFeedbackChange={triggerRefresh} onSegmentCorrection={triggerRefresh} uiMode="advanced" refreshTrigger={statsVersion} currentTime={0} />
                </ErrorBoundary>
                <ErrorBoundary>
                  <RallyEventTable videoId={uploadData.video_id} onSeek={handleSeek} onFeedbackChange={triggerRefresh} />
                </ErrorBoundary>
              </div>
              <div className="video-panel">
                {videoUrl && (
                  <VideoPlayer ref={videoPlayerRef} videoUrl={videoUrl} />
                )}
                <VoliChat mode="match" videoId={uploadData.video_id} />
              </div>
            </div>
          </section>
        )}

        {appState === 'error' && (
          <section className="error-section page-transition">
            <div className="error-content">
              <h2>Processing Failed</h2>
              <p>{errorMessage}</p>
              <button type="button" className="retry-btn" onClick={handleReset}>
                Try Again
              </button>
            </div>
          </section>
        )}
      </main>

    </div>
  );
}

export default App;
