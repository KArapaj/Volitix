/**
 * Component to display and poll video processing job status.
 * Uses TanStack Query with dynamic refetchInterval based on job status.
 * Includes a stalled-pending guard and hard timeout to prevent infinite polling.
 */
import { useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getJobStatus } from '../services/api';

interface ProcessingStatusProps {
  jobId: number;
  onComplete: () => void;
  onError: (error: string) => void;
  onProgress?: (progress: number, status: 'pending' | 'processing' | 'completed' | 'failed') => void;
}

/** Maximum time (ms) a job can stay in "pending" before the UI declares it stalled. */
const PENDING_TIMEOUT_MS = 2 * 60 * 1000; // 2 minutes
/** Maximum total polling time (ms) before the UI gives up entirely. */
const HARD_TIMEOUT_MS = 60 * 60 * 1000; // 60 minutes (long videos)

export function ProcessingStatus({ jobId, onComplete, onError, onProgress }: ProcessingStatusProps) {
  // Stable refs to avoid re-creating effects when callbacks change
  const onCompleteRef = useRef(onComplete);
  const onErrorRef = useRef(onError);
  const onProgressRef = useRef(onProgress);
  onCompleteRef.current = onComplete;
  onErrorRef.current = onError;
  onProgressRef.current = onProgress;

  // Track when polling started and when the job was first seen as pending
  const pollingStartRef = useRef(Date.now());
  const pendingStartRef = useRef(Date.now());
  const terminalRef = useRef(false);

  const { data: job, error, isError, failureCount } = useQuery({
    queryKey: ['job-status', jobId],
    queryFn: () => getJobStatus(jobId),
    // Adaptive polling: 4s while pending, 2s while processing, stop on terminal states
    // Use query.state.data (not `job`) to avoid TDZ — `job` is the return value of
    // this same useQuery call so it doesn't exist yet when the callback is first set up.
    refetchInterval: (query) => {
      if (terminalRef.current) return false;
      const data = query.state.data;
      if (!data) return 4000;
      if (data.status === 'processing') return 2000;
      return 4000;
    },
    // Keep polling even if the tab is in the background
    refetchIntervalInBackground: true,
    retry: 3,
  });

  // Handle query-level errors (network failures, non-2xx responses, etc.)
  useEffect(() => {
    if (!isError || terminalRef.current) return;
    // Only fire after retries are exhausted (failureCount exceeds retry limit)
    if (failureCount < 4) return;
    terminalRef.current = true;
    const message =
      error instanceof Error
        ? `Failed to reach the server: ${error.message}. Please check your connection and try again.`
        : 'Lost connection to the server. Please check your connection and try again.';
    onErrorRef.current(message);
  }, [isError, failureCount, error]);

  useEffect(() => {
    if (!job || terminalRef.current) return;

    const now = Date.now();

    // Report progress upstream
    onProgressRef.current?.(
      job.progress ?? 0,
      job.status as 'pending' | 'processing' | 'completed' | 'failed',
    );

    // Terminal states
    if (job.status === 'completed') {
      terminalRef.current = true;
      onCompleteRef.current();
      return;
    }
    if (job.status === 'failed') {
      terminalRef.current = true;
      onErrorRef.current(job.error_message || 'Processing failed');
      return;
    }

    // Stalled-pending guard: if the job has been pending too long, bail out
    if (job.status === 'pending') {
      if (now - pendingStartRef.current > PENDING_TIMEOUT_MS) {
        terminalRef.current = true;
        onErrorRef.current(
          'Job has been pending for too long. The processing worker may be offline. ' +
          'Please check that the worker is running and try again.',
        );
        return;
      }
    } else {
      // Reset pending timer once processing starts
      pendingStartRef.current = now;
    }

    // Hard timeout guard
    if (now - pollingStartRef.current > HARD_TIMEOUT_MS) {
      terminalRef.current = true;
      onErrorRef.current(
        'Processing has exceeded the maximum allowed time. ' +
        'The job may still be running in the background.',
      );
    }
  }, [job]);

  const getStatusIcon = () => {
    if (!job) return null;

    switch (job.status) {
      case 'pending':
        return '\u23F3';
      case 'processing':
        return '\uD83D\uDD04';
      case 'completed':
        return '\u2705';
      case 'failed':
        return '\u274C';
      default:
        return '\u2753';
    }
  };

  const getStatusText = () => {
    if (!job) return 'Loading...';

    switch (job.status) {
      case 'pending':
        return 'Waiting to start...';
      case 'processing':
        return `Processing video... ${job.progress}%`;
      case 'completed':
        return 'Processing complete!';
      case 'failed':
        return `Failed: ${job.error_message || 'Unknown error'}`;
      default:
        return 'Unknown status';
    }
  };

  return (
    <div className="processing-status">
      <div className="status-header">
        <span className="status-icon">{getStatusIcon()}</span>
        <span className="status-text">{getStatusText()}</span>
      </div>

      {job && job.status === 'processing' && (
        <div className="progress-container">
          <div className="progress-bar">
            <div
              className="progress-fill processing"
              style={{ width: `${job.progress}%` }}
            ></div>
          </div>
          <span className="progress-label">{job.progress}%</span>
        </div>
      )}

      {job && job.status === 'completed' && (
        <p className="success-message">
          Video analysis complete! View your stats below.
        </p>
      )}
    </div>
  );
}
