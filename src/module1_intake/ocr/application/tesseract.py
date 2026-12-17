"""Run Tesseract.js through Node: one long-lived process per request, or one per read.

Starting Node and loading the vie+eng models costs about 1.6 s on the
development machine, which used to be paid for every full-page read and every
regional recheck. A session keeps loaded workers for the whole request and can
read the normalized and preprocessed pages in parallel.

If the session cannot start, or a read times out (the job cannot be cancelled
inside a worker), it closes and every later read falls back to the original
one-process-per-read mode, so behaviour is never worse than before.
Output files keep exactly the same JSON format in both modes.
"""
from __future__ import annotations

import itertools
import json
import queue
import subprocess
import threading
import time
from pathlib import Path


class OcrCallError(ValueError):
    """Node/Tesseract returned an error for one read."""


class TesseractSession:
    def __init__(self, script: Path, workers: int = 2, startup_timeout: float = 60) -> None:
        self.script = Path(script)
        self.workers = workers
        self.startup_timeout = startup_timeout
        self.process: subprocess.Popen | None = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._settled = threading.Event()  # ready, or the process ended

    # Lifecycle -----------------------------------------------------------
    def __enter__(self) -> 'TesseractSession':
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @property
    def available(self) -> bool:
        return self.process is not None and self.process.poll() is None and self._ready.is_set()

    def start(self) -> None:
        """Launch Node without waiting, so model loading overlaps image preparation."""
        try:
            self.process = subprocess.Popen(
                ['node', str(self.script), '--serve', str(self.workers)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, encoding='utf-8', bufsize=1)
        except OSError:
            self.process = None
            return
        threading.Thread(target=self._read, daemon=True).start()

    def _wait_ready(self, timeout: float) -> None:
        if self.process is None:
            return
        self._settled.wait(min(self.startup_timeout, timeout))
        if not self._ready.is_set():
            self.close()

    def close(self) -> None:
        process, self.process = self.process, None
        self._ready.clear()
        if process is None:
            return
        try:
            process.stdin.close()
            process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()

    def _read(self) -> None:
        process = self.process
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue  # Tesseract may print diagnostics; only JSON lines are protocol.
            if not isinstance(message, dict):
                continue
            if message.get('ready'):
                self._ready.set()
                self._settled.set()
                continue
            with self._lock:
                waiter = self._waiting.pop(message.get('id'), None)
            if waiter:
                waiter.put(message)
        # The process ended: wake every waiting read so it can fall back.
        self._ready.clear()
        self._settled.set()
        with self._lock:
            waiting, self._waiting = self._waiting, {}
        for waiter in waiting.values():
            waiter.put({'ok': False, 'error': 'OCR process ended'})

    # Reads ----------------------------------------------------------------
    def recognize_many(self, jobs: list[tuple[Path, Path, dict | None]], timeout: float) -> list[Exception | None]:
        """Run reads concurrently. Each job writes its output JSON; returns one error (or None) per job."""
        deadline = time.monotonic() + timeout
        self._wait_ready(timeout)
        if not self.available:
            return [self._one_shot(*job, max(.01, deadline - time.monotonic())) for job in jobs]
        waiters = []
        for image, output, options in jobs:
            job_id = next(self._ids)
            waiter = queue.Queue(maxsize=1)
            with self._lock:
                self._waiting[job_id] = waiter
            try:
                self.process.stdin.write(json.dumps({'id': job_id, 'image': str(image), 'output': str(output),
                                                     'options': options or {}}) + '\n')
                self.process.stdin.flush()
            except OSError:
                waiter.put({'ok': False, 'error': 'OCR process unavailable'})
            waiters.append(waiter)
        results: list[Exception | None] = []
        for (image, output, options), waiter in zip(jobs, waiters):
            try:
                message = waiter.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty:
                # A running job cannot be cancelled; stop the session, later reads use one-shot mode.
                self.close()
                results.append(subprocess.TimeoutExpired('node', timeout))
                continue
            if message.get('ok'):
                results.append(None)
            elif message.get('error') in ('OCR process ended', 'OCR process unavailable'):
                results.append(self._one_shot(image, output, options, max(.01, deadline - time.monotonic())))
            else:
                results.append(OcrCallError(message.get('error') or 'OCR failed'))
        return results

    def recognize(self, image: Path, output: Path, options: dict | None = None, timeout: float = 20) -> None:
        error = self.recognize_many([(image, output, options)], timeout)[0]
        if error is not None:
            raise error

    def _one_shot(self, image: Path, output: Path, options: dict | None, timeout: float) -> Exception | None:
        command = ['node', str(self.script), str(image), str(output)]
        if options:
            config = Path(output).with_name(Path(output).stem + '-options.json')
            config.write_text(json.dumps(options), encoding='utf-8')
            command.append(str(config))
        try:
            process = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                                     timeout=timeout, check=False)
        except subprocess.TimeoutExpired as error:
            return error
        return OcrCallError('OCR failed') if process.returncode else None


def run_ocr(engine, image: Path, output: Path, options: dict | None, timeout: float) -> None:
    """Read with a session, or with a script path in one-shot mode (used by tests and callers without a session)."""
    if isinstance(engine, TesseractSession):
        engine.recognize(image, output, options, timeout)
        return
    session = TesseractSession(engine)  # never started: one-shot path only
    error = session._one_shot(image, output, options, timeout)
    if error is not None:
        raise error
