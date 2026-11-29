"""Bounded concurrent execution of independent model units, with per-unit retry and failure isolation.

A unit's work function performs complete() + local validation + accept() on one worker thread, so a
rejected response is never cached. Results are returned in input order so later program-owned steps
(block order, candidate order, cache identities) stay deterministic regardless of completion order."""
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor

from .response_errors import ModelError
from ..operations import Cancelled, check


def with_retries(client, work):
    """Run work() with up to settings.retries extra attempts after a non-fatal failure."""
    attempts = 1 + client.settings.retries
    for attempt in range(attempts):
        check()
        try:
            return work()
        except ModelError as exc:
            client._pending_cache = None  # An unaccepted response from this attempt is discarded.
            if exc.fatal or attempt + 1 == attempts:
                raise


def run_units(client, items, work, progress=None, isolate=True, retry=True):
    """Return [(result, error_message_or_None)] in input order.

    With isolate=True a non-fatal ModelError (after retries) marks only that unit as failed. Cancellation,
    fatal errors (credentials, quota, attempt budget) and unexpected exceptions stop scheduling new units
    and propagate once in-flight units finish. If every unit failed, the first failure propagates.
    retry=False leaves retries to an enclosing with_retries (avoids multiplying attempts)."""
    items = list(items)
    outcomes = [None] * len(items)
    stop, lock, failures = threading.Event(), threading.Lock(), []

    def task(index):
        if stop.is_set():
            return
        try:
            outcome = (with_retries(client, lambda: work(items[index])) if retry else work(items[index]), None)
        except ModelError as exc:
            if exc.fatal or not isolate:
                stop.set()
                with lock:
                    failures.append(exc)
                return
            outcome = (None, exc)
        except BaseException as exc:  # Cancelled and programming errors are never isolated.
            stop.set()
            with lock:
                failures.append(exc)
            return
        with lock:
            outcomes[index] = outcome
            if progress:
                progress(index, outcome)

    workers = max(1, min(client.settings.concurrency, len(items)))
    if workers == 1:
        for index in range(len(items)):
            task(index)
            if stop.is_set():
                break
    else:
        with ThreadPoolExecutor(workers, thread_name_prefix='model-unit') as pool:
            # Each task needs its own context copy so the active operation/cancellation is visible.
            futures = [pool.submit(contextvars.copy_context().run, task, i) for i in range(len(items))]
            for future in futures:
                future.result()
    if failures:
        raise next((f for f in failures if isinstance(f, Cancelled)), failures[0])
    if items and all(error is not None for _, error in outcomes):
        raise outcomes[0][1]
    return [(result, str(error) if error is not None else None) for result, error in outcomes]
