import requests
import psycopg2
import json
import time
from datetime import datetime, timedelta, timezone

# --- CONFIG ---
TYPEFORM_TOKEN = "TYPEFORM_TOKEN"

DB_CONFIG = {
    "host": "localhost",
    "database": "bisa_basi",
    "user": "postgres",
    "password": "postgres",
    "port": "5434"
}

TYPEFORM_API = "https://api.typeform.com"

PAGE_SIZE = 1000
REQUEST_DELAY = 0.5
PARTITION_THRESHOLD = 1000
WINDOW_DAYS = 30


# --- DB ---
def get_conn():
    return psycopg2.connect(**DB_CONFIG)


def get_forms():
    with open('large_forms.json', 'r') as f:
        data = json.load(f)

    return data


def parse_created_at(value):
    """
    `large_forms.json` stores `created_at` as an ISO string.
    The partitioned migration logic expects a `datetime`.
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            # Ensure timezone-aware datetimes for consistent ISO formatting.
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt
        except ValueError:
            pass
    # Safe fallback to keep the script running.
    return datetime(2020, 1, 1, tzinfo=timezone.utc)

# --- INSERT ---
def insert_responses(cur, items, form_id):
    count = 0

    for item in items:
        cur.execute("""
            INSERT INTO tf_responses (
                id, form_id, token, landing_id, response_type,
                landed_at, submitted_at,
                metadata, hidden, calculated,
                variables, outcome, answers,
                thankyou_screen_ref
            )
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (id) DO UPDATE
            SET
                token = EXCLUDED.token,
                landing_id = EXCLUDED.landing_id,
                response_type = EXCLUDED.response_type,
                landed_at = EXCLUDED.landed_at,
                submitted_at = EXCLUDED.submitted_at,
                metadata = EXCLUDED.metadata,
                hidden = EXCLUDED.hidden,
                calculated = EXCLUDED.calculated,
                variables = EXCLUDED.variables,
                outcome = EXCLUDED.outcome,
                answers = EXCLUDED.answers,
                thankyou_screen_ref = EXCLUDED.thankyou_screen_ref,
                synced_at = NOW();
        """, (
            item.get("response_id"),
            form_id,
            item.get("token"),
            item.get("landing_id"),
            item.get("response_type"),
            item.get("landed_at"),
            item.get("submitted_at"),
            json.dumps(item.get("metadata")) if item.get("metadata") else None,
            json.dumps(item.get("hidden")) if item.get("hidden") else None,
            json.dumps(item.get("calculated")) if item.get("calculated") else None,
            json.dumps(item.get("variables")) if item.get("variables") else None,
            json.dumps(item.get("outcome")) if item.get("outcome") else None,
            json.dumps(item.get("answers")) if item.get("answers") else None,
            item.get("thankyou_screen_ref")
        ))

        count += 1

    return count


# --- GET TOTAL ITEMS ---
def get_total_items(form_id):
    headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}

    res = requests.get(
        f"{TYPEFORM_API}/forms/{form_id}/responses",
        headers=headers,
        params={"page_size": 1}
    )

    if res.status_code != 200:
        print(f"[{form_id}] Failed to get total_items")
        return 0

    return res.json().get("total_items", 0)

# --- TIME WINDOWS ---
def generate_windows(start, end, days):
    current = start
    while current < end:
        nxt = current + timedelta(days=days)
        yield current, min(nxt, end)
        current = nxt


# --- PARTITIONED MIGRATION ---
def migrate_partitioned(form_id, created_at):

    print(f"[{form_id}] Using PARTITIONED strategy")

    end = datetime.now(timezone.utc)
    start = created_at

    total_all = 0

    for since, until in generate_windows(start, end, WINDOW_DAYS):

        print(f"[{form_id}] Window {since.date()} → {until.date()}")

        conn = get_conn()
        cur = conn.cursor()

        params = {
            "page_size": PAGE_SIZE,
            "since": since.isoformat().replace("+00:00", "Z"),
            "until": until.isoformat().replace("+00:00", "Z"),
            "response_type": "completed,partial,started"
        }

        headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}
        seen_tokens = set()

        while True:

            res = requests.get(
                f"{TYPEFORM_API}/forms/{form_id}/responses",
                headers=headers,
                params=params
            )

            if res.status_code == 429:
                time.sleep(10)
                continue

            if res.status_code != 200:
                print(f"[{form_id}] ERROR:", res.text)
                break

            items = res.json().get("items", [])

            if not items:
                break

            inserted = insert_responses(cur, items, form_id)
            conn.commit()

            total_all += inserted

            print(f"[{form_id}] +{inserted} → {total_all}")

            last_token = items[-1].get("token")

            if not last_token or last_token in seen_tokens:
                break

            seen_tokens.add(last_token)
            params["after"] = last_token

            time.sleep(REQUEST_DELAY)

        cur.close()
        conn.close()

    print(f"[{form_id}] DONE PARTITIONED → {total_all}")


# --- MAIN ---
def main():

    forms = get_forms()

    print(f"Total forms: {len(forms)}")

    for form in forms:
        form_id = form.get("form_id")
        created_at = parse_created_at(form.get("created_at"))
        total_items = form.get("total_items")

        if not form_id:
            # Skip malformed entries in the JSON.
            continue

        print(f"\nProcessing form: {form_id}")

        # total_items = get_total_items(form_id)

        if total_items is not None:
            print(f"[{form_id}] total_items = {total_items}")

        migrate_partitioned(form_id, created_at)


if __name__ == "__main__":
    main()