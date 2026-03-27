import requests
import psycopg2
import json
import time

# --- CONFIGURATION ---
TYPEFORM_TOKEN = 'TYPEFORM_TOKEN'
DB_CONFIG = {
    "host": "localhost",
    "database": "bisa_basi",
    "user": "postgres",
    "password": "postgres",
    "port": "5434"
}

# --- DB INITIALIZATION ---
def init_db():
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    # Create the schema and table if they don't exist
    cur.execute("""
        CREATE TABLE IF NOT EXISTS tf_forms (
            id TEXT PRIMARY KEY,
            title TEXT,
            data JSONB,
            synced_at TIMESTAMPTZ DEFAULT NOW()
        );
    """)
    conn.commit()
    return conn, cur

# --- MIGRATION LOGIC ---
def migrate_form_metadata():
    conn, cur = init_db()
    headers = {"Authorization": f"Bearer {TYPEFORM_TOKEN}"}
    page = 1
    page_size = 200  # Max allowed by Typeform
    
    print("Starting Form Metadata Migration...")

    while True:
        # Step A: Retrieve forms from Typeform
        url = "https://api.typeform.com/forms"
        params = {"page": page, "page_size": page_size}
        
        response = requests.get(url, headers=headers, params=params)
        
        if response.status_code != 200:
            print(f"Error: {response.status_code} - {response.text}")
            break
            
        data = response.json()
        forms = data.get('items', [])
        
        if not forms:
            print("Migration complete: No more forms found.")
            break

        # Step B: Upsert into PostgreSQL
        for form in forms:
            form_id = form['id']
            title = form['title']
            created_at = form['created_at']

            form_data = {
                "type": form.get("type"),
                "_links": form.get("_links"),
                "settings": form.get("settings"),
                "theme": form.get("theme"),
                "self": form.get("self")
            }
            
            # Use UPSERT (ON CONFLICT) to allow re-running the script safely
            cur.execute("""
                INSERT INTO tf_forms (id, title, data, created_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE 
                SET title = EXCLUDED.title, data = EXCLUDED.data, synced_at = NOW(), created_at = EXCLUDED.created_at;
            """, (form_id, title, json.dumps(form_data), created_at))
            
        conn.commit()
        print(f"Synced {len(forms)} forms from page {page}...")
        
        # Step C: Rate Limit Management
        page += 1
        time.sleep(1) # Safe buffer to respect 2 requests/sec limit

    cur.close()
    conn.close()

if __name__ == "__main__":
    migrate_form_metadata()
