#!/usr/bin/env python
"""
RQ Worker runner for video processing jobs.

Usage:
    python run_worker.py

Requires Redis server to be running on localhost:6379 (default).
Environment variables:
    REDIS_HOST - Redis host (default: localhost)
    REDIS_PORT - Redis port (default: 6379)
    REDIS_DB - Redis database number (default: 0)
"""
import sys
from pathlib import Path

# Add src directory to path for imports
src_path = Path(__file__).parent / "src"
sys.path.insert(0, str(src_path))

import platform
from rq import Worker, SimpleWorker
from vb_backend.workers.queue_config import redis_conn, video_queue


def main():
    print("Starting RQ Worker for video processing...")
    print(f"Listening on queue: {video_queue.name}")
    print("Press Ctrl+C to stop\n")

    # Use SimpleWorker on Windows (no fork support)
    if platform.system() == "Windows":
        print("Running on Windows - using SimpleWorker\n")
        worker = SimpleWorker([video_queue], connection=redis_conn)
    else:
        worker = Worker([video_queue], connection=redis_conn)

    worker.work(with_scheduler=True)


if __name__ == "__main__":
    main()

