-- The firm's optional license key (app/license): one row at most. It only shows the firm's name.

CREATE TABLE IF NOT EXISTS license_key (
    id        INTEGER PRIMARY KEY CHECK (id = 1),
    key_text  TEXT NOT NULL,
    saved_at  TEXT NOT NULL
);
