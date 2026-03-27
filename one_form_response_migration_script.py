import requests
import psycopg2
import json
import time
from datetime import datetime, timedelta, timezone

# --- CONFIG ---
TYPEFORM_TOKEN = "TYPEFORM_ACCESS"

# FILL WITH SPECIFIC FORM ID TARGET
FORM_ID = "ONE_FORM_ID"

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


def get_form_created_at(form_id):
    conn = get_conn()
    cur = conn.cursor()

    cur.execute("SELECT created_at FROM tf_forms WHERE id = %s", (form_id,))
    row = cur.fetchone()

    cur.close()
    conn.close()

    if row and row[0]:
        return row[0]

    # fallback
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
            ON CONFLICT (id) DO NOTHING;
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
            item.get("thankyou_screen", {}).get("ref") if item.get("thankyou_screen") else None
        ))

        count += 1

    return count


# --- GET TOTAL ---
def get_total_items(form_id):
    headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}

    res = requests.get(
        f"{TYPEFORM_API}/forms/{form_id}/responses",
        headers=headers,
        params={"page_size": 1}
    )

    if res.status_code != 200:
        print("Failed to get total_items")
        return 0

    return res.json().get("total_items", 0)


# --- NORMAL ---
def migrate_normal(form_id):

    print("\n🚀 Using NORMAL pagination")

    conn = get_conn()
    cur = conn.cursor()

    headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}

    params = {
        "page_size": PAGE_SIZE,
        "response_type": "completed,partial,started"
    }

    seen_tokens = set()
    total = 0
    page = 1

    while True:

        print(f"\nPAGE {page}")

        res = requests.get(
            f"{TYPEFORM_API}/forms/{form_id}/responses",
            headers=headers,
            params=params
        )

        if res.status_code == 429:
            time.sleep(10)
            continue

        if res.status_code != 200:
            print("ERROR:", res.text)
            break

        items = res.json().get("items", [])

        if not items:
            break

        print("Fetched:", len(items))

        inserted = insert_responses(cur, items, form_id)
        conn.commit()

        total += inserted

        print(f"+{inserted} → {total}")

        last_token = items[-1].get("token")

        if not last_token or last_token in seen_tokens:
            print("Stop condition hit")
            break

        seen_tokens.add(last_token)
        params["after"] = last_token

        page += 1
        time.sleep(REQUEST_DELAY)

    cur.close()
    conn.close()

    print("✅ FINAL TOTAL (NORMAL):", total)


# --- PARTITION ---
def generate_windows(start, end, days):
    current = start
    while current < end:
        nxt = current + timedelta(days=days)
        yield current, min(nxt, end)
        current = nxt


def migrate_partitioned(form_id, created_at):

    print("\n🧩 Using PARTITIONED strategy")

    end = datetime.now(timezone.utc)
    start = created_at

    grand_total = 0

    for since, until in generate_windows(start, end, WINDOW_DAYS):

        print(f"\nWindow: {since.date()} → {until.date()}")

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

        page = 1

        while True:

            print(f"  PAGE {page}")

            res = requests.get(
                f"{TYPEFORM_API}/forms/{form_id}/responses",
                headers=headers,
                params=params
            )

            if res.status_code == 429:
                time.sleep(10)
                continue

            if res.status_code != 200:
                print("  ERROR:", res.text)
                break

            items = res.json().get("items", [])

            if not items:
                break

            print("  Fetched:", len(items))

            inserted = insert_responses(cur, items, form_id)
            conn.commit()

            grand_total += inserted

            print(f"  +{inserted} → {grand_total}")

            last_token = items[-1].get("token")

            if not last_token or last_token in seen_tokens:
                print("  Stop condition")
                break

            seen_tokens.add(last_token)
            params["after"] = last_token

            page += 1
            time.sleep(REQUEST_DELAY)

        cur.close()
        conn.close()

    print("\n✅ FINAL TOTAL (PARTITIONED):", grand_total)


# --- MAIN ---
def main():

    print(f"Processing form: {FORM_ID}")

    total_items = get_total_items(FORM_ID)
    print("Total items:", total_items)

    created_at = get_form_created_at(FORM_ID)
    print("Created at:", created_at)

    if total_items <= PARTITION_THRESHOLD:
        migrate_normal(FORM_ID)
    else:
        migrate_partitioned(FORM_ID, created_at)


if __name__ == "__main__":
    main()