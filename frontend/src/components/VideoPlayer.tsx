/**
 * Video player component with seek-to-timestamp support.
 * Displayed in the right panel of the dashboard layout.
 * Uses throttled timeupdate to reduce re-renders.
 */
import { useEffect, useRef, useImperativeHandle, forwardRef, useState, useCallback } from 'react';

const API_HOST = 'http://localhost:8000';

export interface VideoPlayerHandle {
  seekTo: (seconds: number) => void;
}

interface VideoPlayerProps {
  videoUrl: string;
}

export const VideoPlayer = forwardRef<VideoPlayerHandle, VideoPlayerProps>(
  ({ videoUrl }, ref) => {
    const videoRef = useRef<HTMLVideoElement>(null);
    const [currentTime, setCurrentTime] = useState(0);
    const [duration, setDuration] = useState(0);
    const lastUpdateRef = useRef(0);

    useImperativeHandle(ref, () => ({
      seekTo: (seconds: number) => {
        if (videoRef.current) {
          videoRef.current.currentTime = seconds;
          videoRef.current.play().catch(() => {});
        }
      },
    }));

    // Throttled time update — only update state every 250ms to reduce re-renders
    const handleTimeUpdate = useCallback(() => {
      const now = performance.now();
      if (now - lastUpdateRef.current > 250) {
        lastUpdateRef.current = now;
        if (videoRef.current) {
          setCurrentTime(videoRef.current.currentTime);
        }
      }
    }, []);

    useEffect(() => {
      const video = videoRef.current;
      if (!video) return;

      const handleLoadedMetadata = () => setDuration(video.duration);

      video.addEventListener('timeupdate', handleTimeUpdate);
      video.addEventListener('loadedmetadata', handleLoadedMetadata);

      return () => {
        video.removeEventListener('timeupdate', handleTimeUpdate);
        video.removeEventListener('loadedmetadata', handleLoadedMetadata);
      };
    }, [handleTimeUpdate]);

    const formatTime = (seconds: number): string => {
      const mins = Math.floor(seconds / 60);
      const secs = Math.floor(seconds % 60);
      return `${mins}:${secs.toString().padStart(2, '0')}`;
    };

    return (
      <div className="video-player">
        <video
          ref={videoRef}
          src={`${API_HOST}${videoUrl}`}
          controls
          preload="metadata"
          className="video-element"
        />
        <div className="video-time-display">
          <span>{formatTime(currentTime)}</span>
          <span> / </span>
          <span>{formatTime(duration)}</span>
        </div>
      </div>
    );
  }
);

VideoPlayer.displayName = 'VideoPlayer';
