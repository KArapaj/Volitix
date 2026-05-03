/**
 * Video upload component with drag-and-drop support.
 * Uses real network-backed upload progress and supports cancellation.
 * Includes a skill level picker (Sportas UK 1–5) that adjusts detection thresholds.
 */
import { useCallback, useState, useRef } from 'react';
import { useDropzone } from 'react-dropzone';
import { uploadVideo } from '../services/api';
import type { UploadResponse } from '../services/api';
import { useToast } from './Toast';

interface VideoUploaderProps {
  onUploadComplete: (response: UploadResponse) => void;
}

const SKILL_LEVELS = [
  { level: 1, label: 'Beginner', desc: 'Learning the basics — underhand serves, no spiking yet' },
  { level: 2, label: 'Lower Inter', desc: '3-touch awareness, overhand serve, basic receive' },
  { level: 3, label: 'Mid Inter', desc: 'Solid fundamentals, 70%+ serve accuracy, proficient blocking' },
  { level: 4, label: 'Upper Inter', desc: 'Zone serving, 5-1/6-2 formations, 90%+ serve accuracy' },
  { level: 5, label: 'Advanced', desc: 'Competitive club/elite — all positions at high consistency' },
];

export function VideoUploader({ onUploadComplete }: VideoUploaderProps) {
  const [skillLevel, setSkillLevel] = useState(3);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadProgress, setUploadProgress] = useState(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const toast = useToast();

  const handleCancel = useCallback(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    setUploading(false);
    setUploadProgress(0);
    toast.success('Upload cancelled');
  }, [toast]);

  const onDrop = useCallback(async (acceptedFiles: File[]) => {
    if (acceptedFiles.length === 0) return;

    const file = acceptedFiles[0];

    if (!file.type.startsWith('video/')) {
      setError('Please upload a video file');
      return;
    }

    setUploading(true);
    setError(null);
    setUploadProgress(0);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const response = await uploadVideo(file, {
        onProgress: (percent) => setUploadProgress(percent),
        signal: controller.signal,
        skillLevel,
      });

      setUploadProgress(100);
      toast.success('Video uploaded — analysis starting...');
      onUploadComplete(response);
    } catch (err) {
      if (controller.signal.aborted) return;
      const msg = err instanceof Error ? err.message : 'Upload failed';
      setError(msg);
      toast.error(msg);
    } finally {
      abortControllerRef.current = null;
      setUploading(false);
    }
  }, [onUploadComplete, toast, skillLevel]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: { 'video/*': ['.mp4', '.avi', '.mov', '.mkv', '.webm'] },
    maxFiles: 1,
    disabled: uploading,
  });

  return (
    <div className="uploader-container">
      {/* Skill level picker */}
      {!uploading && (
        <div className="skill-level-picker">
          <p className="skill-level-label">What is the players' level?</p>
          <div className="skill-level-options">
            {SKILL_LEVELS.map(({ level, label, desc }) => (
              <button
                key={level}
                type="button"
                className={`skill-level-card${skillLevel === level ? ' active' : ''}`}
                onClick={() => setSkillLevel(level)}
                title={desc}
              >
                <span className="skill-level-num">{level}</span>
                <span className="skill-level-name">{label}</span>
              </button>
            ))}
          </div>
          {skillLevel && (
            <p className="skill-level-desc">
              {SKILL_LEVELS.find(s => s.level === skillLevel)?.desc}
            </p>
          )}
        </div>
      )}

      {/* Drop zone */}
      <div
        {...getRootProps()}
        className={`dropzone ${isDragActive ? 'active' : ''} ${uploading ? 'disabled' : ''}`}
      >
        <input {...getInputProps()} />

        {uploading ? (
          <div className="upload-progress">
            <div className="spinner"></div>
            <p>Uploading video... {uploadProgress}%</p>
            <div className="progress-bar" style={{ '--progress-width': `${uploadProgress}%` } as React.CSSProperties}>
              <div className="progress-fill"></div>
            </div>
            <button
              type="button"
              className="retry-btn"
              onClick={(e) => { e.stopPropagation(); handleCancel(); }}
              style={{ marginTop: '0.75rem' }}
            >
              Cancel Upload
            </button>
          </div>
        ) : isDragActive ? (
          <p>Drop the video here...</p>
        ) : (
          <div className="upload-prompt">
            <svg className="upload-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
            <p>Drag & drop a volleyball game video here</p>
            <p className="subtext">or click to select a file</p>
            <p className="formats">Supported: MP4, AVI, MOV, MKV, WebM</p>
          </div>
        )}
      </div>

      {error && (
        <div className="error-message">
          {error}
          <button
            type="button"
            className="retry-btn"
            onClick={() => setError(null)}
            style={{ marginLeft: '0.5rem' }}
          >
            Dismiss
          </button>
        </div>
      )}
    </div>
  );
}