# Typeform → PostgreSQL Migration Guide

This guide walks you through setting up your environment and running the migration pipeline step by step.

---

# 🚀 1. Setup Python Environment

First, make sure Python is installed on your machine.

### Install Python (Mac)

```bash
brew install python
```

### Verify Installation

```bash
python3 --version
```

---

# 🧪 Test Python (Hello World)

Create a file:

```bash
touch hello_world.py
```

Add this content:

```python
print("Hello, World!")
```

Run it:

```bash
python3 hello_world.py
```

If you see:

```text
Hello, World!
```

✅ Your Python environment is ready.

---

# ⚙️ 2. Configure Environment Variables

You need to configure:

- `TYPEFORM_TOKEN`
- Database credentials (`DB_CONFIG`)

You can either:

Edit your scripts:

```python
TYPEFORM_TOKEN = "your_token_here"

DB_CONFIG = {
    "host": "localhost",
    "database": "your_db",
    "user": "your_user",
    "password": "your_password",
    "port": "5434"
}
```

Feel free to use dotenv, .env.example is available for general guideline.

---

# 🗂️ 3. Migrate Forms (Metadata)

Run:

```bash
python3 form_migration_script.py
```

This will:

- create `tf_forms` table
- insert all Typeform forms
- store metadata (including `created_at`)

---

# 🧱 4. Prepare Database (Responses Table)

Open:

```text
typeform_migration_query_helper.sql
```

Run the SQL commands inside your database:

- create `tf_responses` table
- create indexes (important for performance)
- helper query to count responses per form

Example check:

```sql
SELECT COUNT(*) FROM tf_responses WHERE form_id = 'YOUR_FORM_ID';
```

---

# 🧠 5. Run Planner (Classification Step, OPTIONAL)

This step is optional if `small_forms.json`, `large_forms.json`, and `skipped_forms.json` already exist.
If needed for verification, move the these json files to other dir and then run the `v2_planner.py` script.

Run:

```bash
python3 v2_planner.py
```

This will:

- fetch `total_items` per form
- classify into:
  - `small_forms.json`
  - `large_forms.json`
  - `skipped_forms.json` (not used further)

---

# 📂 Output Files

```text
small_forms.json   → forms with ≤ ~1000 responses
large_forms.json   → forms with > ~1000 responses
skipped_forms.json → forms with 0 responses (ignored)
```

---

# ⚡ 6. Execute Small Forms Migration

Run:

```bash
python3 executor_small_forms.py
```

This will:

- process small forms
- use fast cursor pagination
- complete quickly

---

# 🧩 7. Execute Large Forms Migration

Run:

```bash
python3 executor_large_forms.py
```

This will:

- process large forms
- use time-partitioned strategy
- run slower but safely (no missing data)

---

# ✅ 8. Verify Data

Run SQL:

```sql
SELECT COUNT(*) FROM tf_responses WHERE form_id = 'YOUR_FORM_ID';
```

Compare with:

- Typeform API (Postman)
- expected `total_items`

---

# 🔁 Retry Strategy

- You can rerun:
  - `executor_small_forms.py` anytime (fast & safe)
  - `executor_large_forms.py` (idempotent, safe due to `ON CONFLICT`)
  - `one_form_response_migration_script.py` run this to migrate a specific formId responses

---

# 💡 Notes

- `skipped_forms.json` is not used further
- Scripts are **idempotent** (safe to rerun)
- Large forms use **time partitioning** to avoid API limitations

---

# 🎯 Summary

```text
1. Setup Python
2. Configure environment
3. Run form migration
4. Prepare DB schema
5. Run planner
6. Run small executor
7. Run large executor
8. Verify results
```

---