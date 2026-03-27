-- RUN THIS FIRST TO CREATE TF_RESPONSES
CREATE TABLE IF NOT EXISTS tf_responses (
            id TEXT PRIMARY KEY,
            form_id TEXT,
            token TEXT,
            landing_id TEXT,
            response_type TEXT,
            landed_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            metadata JSONB,
            hidden JSONB,
            calculated JSONB,
            variables JSONB,
            outcome JSONB,
            answers JSONB,
            thankyou_screen_ref TEXT,
            synced_at TIMESTAMPTZ DEFAULT NOW()
        );

-- For faster query, run this after creating tf_responses table
CREATE INDEX IF NOT EXISTS idx_tf_responses_form_id
ON tf_responses(form_id);

-- This query used to check if a form responses total_items already synced with typeform actual data
SELECT COUNT(*) from tf_responses where form_id = 'NVbhNxW2';


