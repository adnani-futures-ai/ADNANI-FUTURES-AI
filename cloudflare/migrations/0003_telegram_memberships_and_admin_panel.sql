-- Telegram control panel, approval-based memberships, subscription plans and admin broadcasts.
-- All monetary amounts are stored as integer minor units with an explicit currency code.
CREATE TABLE IF NOT EXISTS bot_users (
  telegram_user_id TEXT PRIMARY KEY,
  chat_id TEXT NOT NULL,
  username TEXT,
  first_name TEXT,
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','ACTIVE','REJECTED','BLOCKED')),
  joined_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bot_users_status ON bot_users(status, joined_at DESC);

CREATE TABLE IF NOT EXISTS subscription_plans (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  price_minor INTEGER NOT NULL DEFAULT 0 CHECK (price_minor >= 0),
  currency TEXT NOT NULL DEFAULT 'USD',
  duration_days INTEGER NOT NULL CHECK (duration_days BETWEEN 1 AND 3650),
  features_json TEXT NOT NULL DEFAULT '[]',
  is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS membership_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  telegram_user_id TEXT NOT NULL REFERENCES bot_users(telegram_user_id),
  plan_id INTEGER NOT NULL REFERENCES subscription_plans(id),
  status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
  requested_at TEXT NOT NULL,
  decided_at TEXT,
  decided_by TEXT,
  admin_note TEXT
);
CREATE INDEX IF NOT EXISTS idx_membership_requests_status ON membership_requests(status, requested_at DESC);

CREATE TABLE IF NOT EXISTS user_subscriptions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  telegram_user_id TEXT NOT NULL REFERENCES bot_users(telegram_user_id),
  plan_id INTEGER NOT NULL REFERENCES subscription_plans(id),
  status TEXT NOT NULL CHECK (status IN ('ACTIVE','EXPIRED','CANCELLED')),
  starts_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  price_minor_at_purchase INTEGER NOT NULL,
  currency_at_purchase TEXT NOT NULL,
  approved_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_user_subscriptions_user ON user_subscriptions(telegram_user_id, status, expires_at DESC);

CREATE TABLE IF NOT EXISTS admin_broadcasts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_by TEXT NOT NULL,
  audience TEXT NOT NULL CHECK (audience IN ('ALL_ACTIVE','PLAN','USER')),
  audience_ref TEXT,
  message_text TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('DRAFT','QUEUED','SENDING','COMPLETED','PARTIAL','FAILED','CANCELLED')),
  total_count INTEGER NOT NULL DEFAULT 0,
  sent_count INTEGER NOT NULL DEFAULT 0,
  failed_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_admin_broadcasts_created ON admin_broadcasts(created_at DESC);

CREATE TABLE IF NOT EXISTS broadcast_deliveries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  broadcast_id INTEGER NOT NULL REFERENCES admin_broadcasts(id) ON DELETE CASCADE,
  telegram_user_id TEXT NOT NULL REFERENCES bot_users(telegram_user_id),
  status TEXT NOT NULL CHECK (status IN ('PENDING','SENT','FAILED')),
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  sent_at TEXT,
  UNIQUE (broadcast_id, telegram_user_id)
);
CREATE INDEX IF NOT EXISTS idx_broadcast_deliveries_status ON broadcast_deliveries(broadcast_id, status);

CREATE TABLE IF NOT EXISTS admin_audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  admin_telegram_user_id TEXT NOT NULL,
  action TEXT NOT NULL,
  target_ref TEXT,
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_admin_audit_log_created ON admin_audit_log(created_at DESC);

CREATE TABLE IF NOT EXISTS telegram_ui_state (
  telegram_user_id TEXT PRIMARY KEY,
  state TEXT NOT NULL,
  payload_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);

INSERT OR IGNORE INTO subscription_plans
(code,title,description,price_minor,currency,duration_days,features_json,is_active,created_at,updated_at)
VALUES
('BASIC','پایه','وضعیت رصد، فهرست پایش و پنج اسکن اخیر',0,'USD',30,'["status","watchlist","history"]',1,datetime('now'),datetime('now')),
('PRO','حرفه‌ای','اسکن دستی و دریافت هشدارهای WATCH',0,'USD',30,'["status","watchlist","history","watch_alerts","priority","manual_scan"]',1,datetime('now'),datetime('now')),
('VIP','ویژه','تمام امکانات حرفه‌ای به‌همراه تاریخچه گسترده‌تر',0,'USD',30,'["status","watchlist","history","watch_alerts","priority","vip","manual_scan","extended_history"]',1,datetime('now'),datetime('now'));
