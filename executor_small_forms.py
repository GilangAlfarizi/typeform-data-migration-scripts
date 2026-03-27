import requests
import psycopg2
import json
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# --- CONFIG ---
TYPEFORM_TOKEN = "TYPEFORM_TOKEN"

DB_CONFIG = {
    "host": "localhost",
    "database": "database_name",
    "user": "postgres",
    "password": "postgres",
    "port": "5434"
}

TYPEFORM_API = "https://api.typeform.com"

PAGE_SIZE = 1000
REQUEST_DELAY = 0.5
MAX_WORKERS = 5   # 🔥 tune this (3–8 is safe)

# thread-safe print
print_lock = threading.Lock()


def log(msg):
    with print_lock:
        print(msg)


# --- DB CONNECTION PER THREAD ---
def get_connection():
    return psycopg2.connect(**DB_CONFIG)


# --- GET FORM IDS ---
def get_form_ids():
    with open('small_forms.json', 'r') as f:
        data = json.load(f)
    return [item['form_id'] for item in data]


# --- INSERT ---
def insert_responses(cur, responses, form_id):
    inserted = 0

    for item in responses:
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
        inserted += 1

    return inserted


# --- WORKER FUNCTION ---
def migrate_single_form(form_id):

    conn = get_connection()
    cur = conn.cursor()

    headers = {
        "Authorization": f"Bearer {TYPEFORM_TOKEN}"
    }

    url = f"{TYPEFORM_API}/forms/{form_id}/responses"

    params = {
        "page_size": PAGE_SIZE,
        "response_type": "completed,partial,started",
    }

    seen_tokens = set()
    total = 0

    log(f"[START] {form_id}")

    while True:

        res = requests.get(url, headers=headers, params=params)

        if res.status_code == 429:
            log(f"[{form_id}] Rate limited → sleep")
            time.sleep(10)
            continue

        if res.status_code != 200:
            log(f"[{form_id}] ERROR {res.status_code}")
            break

        data = res.json()
        items = data.get("items", [])

        if not items:
            break

        inserted = insert_responses(cur, items, form_id)
        conn.commit()

        total += inserted

        log(f"[{form_id}] +{inserted} → {total}")

        last_token = items[-1].get("token")

        if not last_token or last_token in seen_tokens:
            break

        seen_tokens.add(last_token)
        params["after"] = last_token

        time.sleep(REQUEST_DELAY)

    cur.close()
    conn.close()

    log(f"[DONE] {form_id} → {total}")
    return form_id, total


# --- MAIN ---
def migrate_all():

    form_ids = get_form_ids()
    log(f"Total forms: {len(form_ids)}")

    results = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = [
            executor.submit(migrate_single_form, form_id)
            for form_id in form_ids
        ]

        for future in as_completed(futures):
            results.append(future.result())

    log("\n=== SUMMARY ===")
    for form_id, total in results:
        log(f"{form_id}: {total}")


if __name__ == "__main__":
    migrate_all()