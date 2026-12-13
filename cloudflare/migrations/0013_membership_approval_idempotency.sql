-- Add a unique decision token so concurrent Telegram callbacks cannot approve one request twice.
ALTER TABLE membership_requests ADD COLUMN decision_token TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_membership_requests_decision_token
  ON membership_requests(decision_token) WHERE decision_token IS NOT NULL;
