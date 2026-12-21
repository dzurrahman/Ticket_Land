-- Skema khusus branch eksperimen load-eval (bukan bagian dari PR perbaikan).
ALTER TABLE ticket_categories
  ADD COLUMN version INT NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS email_outbox (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  order_id INT NOT NULL,
  recipient VARCHAR(120) NOT NULL,
  subject VARCHAR(255) NOT NULL,
  payload LONGTEXT NOT NULL,
  status ENUM('PENDING', 'SENT', 'FAILED') NOT NULL DEFAULT 'PENDING',
  attempts INT NOT NULL DEFAULT 0,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  processed_at DATETIME(6) NULL,
  INDEX idx_outbox_status (status, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
