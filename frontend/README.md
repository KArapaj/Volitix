# Volitix frontend

A single-page app built with React 19, TypeScript and Vite 7. You upload a match video, follow its processing job, and review the results. The backend and the overall architecture are described in the [root README](../README.md).

## What it does

| Route | File | Purpose |
|---|---|---|
| `/` | `src/App.tsx` | Landing page and upload (upload progress shown, cancellable). Then a job progress view. Then the results: action stats, game-state timeline, video player, rally table and the AI-coach chat. |
| `/report/:videoId` | `src/pages/ReportPage.tsx` | Report view for a processed video, with PDF export |
| `/history` | `src/pages/HistoryPage.tsx` | Previously processed videos, with delete |

Things a user can do on the results screens:

- Click a timeline event or segment and the video seeks to it (`VideoPlayer` exposes `seekTo`).
- Correct a game-state segment, add a missing one, or override a service cross-validation flag (`ActionTimeline`).
- Confirm, reject or relabel a detection (`RallyEventTable`). This is stored as feedback through the API.
- Export a PDF report (`@react-pdf/renderer`, `CoachReportPDF`) or download the full analytics JSON.
- Chat with the AI coach, about a specific match or in general (`VoliChat`).

## Run it

```bash
npm ci
npm run dev      # http://localhost:5173, expects the API on http://localhost:8000
npm run build    # type-check (tsc -b) + production build into dist/; this is what CI runs
npm run lint     # ESLint; currently reports existing errors and is not part of CI
```

Use Node.js 22 or newer (CI uses Node 24). The dev server needs the FastAPI backend running. To process videos it also needs the worker; see the root README.

## How it talks to the API

- **One typed client:** every HTTP call goes through `src/services/api.ts`. It is a single axios instance with `baseURL: '/api'` and one typed function per endpoint (`uploadVideo`, `getJobStatus`, `getActionTimeline`, `updateGameSegment`, `submitFeedback`, …).
- **Dev proxy:** `vite.config.ts` forwards `/api`, `/videos` (uploaded files) and `/snapshots` (annotated frames) to `http://localhost:8000`, so the browser only ever talks to the Vite origin. There is no separate API-URL setting. A production deployment would have to route those three paths to the backend in the same way.
- **Server state:** handled with TanStack Query (`src/main.tsx`: `staleTime` 5 min, `gcTime` 15 min, 2 retries).
- **Job polling:** `ProcessingStatus` polls `GET /api/jobs/{id}` every 2 s while the job is processing and every 4 s while it is pending. Polling stops when the job completes or when requests keep failing.
