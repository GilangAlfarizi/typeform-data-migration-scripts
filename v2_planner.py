import requests
import psycopg2
import json
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

TYPEFORM_TOKEN = "TYPEFORM_TOKEN"

DB_CONFIG = {
    "host": "localhost",
    "database": "bisa_basi",
    "user": "postgres",
    "password": "postgres",
    "port": "5434"
}

TYPEFORM_API = "https://api.typeform.com"

SMALL_THRESHOLD = 1000
PLANNER_MAX_WORKERS = 6
PLANNER_REQUESTS_PER_SECOND = 2


class IntervalRateLimiter:
    """
    Global limiter to cap request start rate across worker threads.
    This helps stay under Typeform rate limits while still overlapping IO.
    """

    def __init__(self, requests_per_second: float):
        if requests_per_second <= 0:
            raise ValueError("requests_per_second must be > 0")
        self._interval_s = 1.0 / requests_per_second
        self._lock = threading.Lock()
        self._next_allowed = time.monotonic()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now >= self._next_allowed:
                wait_s = 0.0
                self._next_allowed = now + self._interval_s
            else:
                wait_s = self._next_allowed - now
                # Reserve this thread's slot in the schedule.
                self._next_allowed += self._interval_s

        if wait_s > 0:
            time.sleep(wait_s)

    def pause(self, seconds: float) -> None:
        # Apply backoff globally by pushing the next allowed timestamp forward.
        if seconds <= 0:
            return
        with self._lock:
            candidate = time.monotonic() + seconds
            if candidate > self._next_allowed:
                self._next_allowed = candidate


_thread_local = threading.local()


def get_thread_session() -> requests.Session:
    # requests.Session enables connection pooling; one session per thread is safe.
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        _thread_local.session = session
    return session


def get_conn():
    return psycopg2.connect(**DB_CONFIG)


def get_forms():
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("SELECT id, created_at FROM tf_forms")
    rows = cur.fetchall()

    cur.close()
    conn.close()

    return rows


def get_total_items(form_id, rate_limiter: IntervalRateLimiter):
    headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}
    params = {"page_size": 1, "response_type": "completed,partial,started"}

    session = get_thread_session()
    url = f"{TYPEFORM_API}/forms/{form_id}/responses"

    # Retry a few times for transient failures and rate limiting.
    max_attempts = 6
    for attempt in range(max_attempts):
        rate_limiter.wait()

        try:
            res = session.get(url, headers=headers, params=params, timeout=30)
        except requests.RequestException:
            # Backoff a bit and retry (connection errors are transient most of the time).
            rate_limiter.pause(min(8, 1.5 * (attempt + 1)))
            continue

        if res.status_code == 200:
            return res.json().get("total_items")

        if res.status_code == 429:
            retry_after = res.headers.get("Retry-After")
            if retry_after is not None:
                try:
                    backoff_s = float(retry_after)
                except ValueError:
                    backoff_s = 2 ** attempt
            else:
                backoff_s = 2 ** attempt

            # Keep it bounded.
            backoff_s = min(backoff_s, 60)
            rate_limiter.pause(backoff_s)
            continue

        return None

    return None


def main():

    forms = get_forms()

    small = []
    large = []
    skipped = []

    print(f"Scanning {len(forms)} forms...")

    rate_limiter = IntervalRateLimiter(PLANNER_REQUESTS_PER_SECOND)
    print(f"Planner workers: {PLANNER_MAX_WORKERS}, RPS cap: {PLANNER_REQUESTS_PER_SECOND}")

    futures_map = {}
    with ThreadPoolExecutor(max_workers=PLANNER_MAX_WORKERS) as executor:
        for form_id, created_at in forms:
            future = executor.submit(get_total_items, form_id, rate_limiter)
            futures_map[future] = (form_id, created_at)

        for future in as_completed(futures_map):
            form_id, created_at = futures_map[future]
            total_items = future.result()

            print(f"{form_id} → {total_items}")

            if not total_items or total_items == 0:
                skipped.append({
                    "form_id": form_id,
                    "created_at": str(created_at),
                    "total_items": total_items
                })
                continue

            if total_items <= SMALL_THRESHOLD:
                small.append({
                    "form_id": form_id,
                    "created_at": str(created_at),
                    "total_items": total_items
                })
            else:
                large.append({
                    "form_id": form_id,
                    "created_at": str(created_at),
                    "total_items": total_items
                })

    # save files
    with open("small_forms.json", "w") as f:
        json.dump(small, f, indent=2)

    with open("large_forms.json", "w") as f:
        json.dump(large, f, indent=2)

    with open("skipped_forms.json", "w") as f:
        json.dump(skipped, f, indent=2)

    print("\nDone:")
    print(f"Small: {len(small)}")
    print(f"Large: {len(large)}")
    print(f"Skipped: {len(skipped)}")


if __name__ == "__main__":
    main()