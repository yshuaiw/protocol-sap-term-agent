"""One shared, secret-free request admission gate for a single backend process (RPM and optional TPM)."""
import threading
import time
from collections import deque

from .rate_policy import valid_rpm, valid_tpm
from ..operations import check, CURRENT


class RequestLimiter:
    def __init__(self, clock=time.monotonic, sleep=time.sleep, window=60, safety=.05):
        self.clock, self.sleep, self.window, self.safety = clock, sleep, window, safety
        self.lock = threading.Lock()
        self.buckets = {}

    def bucket(self, provider, model):
        return self.buckets.setdefault((provider, model), {'events': deque(), 'tokens': deque(), 'cooldown': 0})

    def acquire(self, provider, model, rpm, tpm=None, tokens=0, ticket=None):
        """Wait until both the request and token windows admit this attempt; return seconds waited.

        tokens is the caller's conservative estimate (input plus reserved output). A single request larger
        than the TPM cap is admitted only into an empty token window rather than waiting forever."""
        if not valid_rpm(rpm):
            raise ValueError('RPM must be an integer from 1 to 100,000.')
        if tpm is not None and not valid_tpm(tpm):
            raise ValueError('TPM must be an integer from 1,000 to 100,000,000.')
        started = self.clock()
        while True:
            check()
            with self.lock:
                now = self.clock()
                bucket = self.bucket(provider, model)
                events, spent = bucket['events'], bucket['tokens']
                horizon = now - self.window - self.safety
                while events and events[0][0] <= horizon:
                    events.popleft()
                while spent and spent[0][0] <= horizon:
                    spent.popleft()
                # Saving a higher cap never clears usage or overrides a recently stricter operation.
                effective = min([rpm, *(limit for _, limit in events)])
                ready = max(now, bucket['cooldown'])
                if events:
                    ready = max(ready, events[-1][0] + self.window / effective + self.safety)
                if len(events) >= effective:
                    ready = max(ready, events[-effective][0] + self.window + self.safety)
                if tpm is not None and spent:
                    cap = min([tpm, *(entry[2] for entry in spent)])
                    excess = sum(entry[1] for entry in spent) + tokens - cap
                    for entry in spent:
                        if excess <= 0:
                            break
                        excess -= entry[1]
                        ready = max(ready, entry[0] + self.window + self.safety)
                delay = ready - now
                if delay <= 1e-8:
                    events.append((now, rpm))
                    if tpm is not None:
                        entry = [now, max(0, int(tokens)), tpm]
                        spent.append(entry)
                        if ticket is not None:
                            ticket['entry'] = entry
                    return max(0, now - started)
            # Never hold the lock during a wait: other models/providers remain independent.
            operation = CURRENT.get()
            if operation:
                operation.wait(min(delay, 1))
            else:
                self.sleep(min(delay, 1))

    def settle(self, ticket, actual):
        """Raise a reservation to reported usage; never lower it (some providers count reserved output)."""
        entry = (ticket or {}).get('entry')
        if entry is not None and isinstance(actual, int) and actual > entry[1]:
            with self.lock:
                entry[1] = actual

    def defer(self, provider, model, seconds):
        with self.lock:
            bucket = self.bucket(provider, model)
            bucket['cooldown'] = max(bucket['cooldown'], self.clock() + seconds)


REQUEST_LIMITER = RequestLimiter()
