<?php

declare(strict_types=1);

/**
 * Worker prototipe untuk branch eksperimen load-eval.
 * Pemakaian: php tools/outbox_worker.php [--once]
 */

require_once __DIR__ . '/../config/config.php';
require_once __DIR__ . '/../app/core/Database.php';
require_once __DIR__ . '/../app/core/Mailer.php';

use App\Core\Database;
use App\Core\Mailer;

$once = in_array('--once', $argv ?? [], true);

while (true) {
    $db = Database::getInstance();
    $db->beginTransaction();
    try {
        $row = $db->query(
            "SELECT * FROM email_outbox WHERE status = 'PENDING' ORDER BY id ASC LIMIT 1 FOR UPDATE"
        )->fetch();

        if (!$row) {
            $db->commit();
            if ($once) {
                break;
            }
            usleep(50000);
            continue;
        }

        $payload = json_decode((string) $row['payload'], true);
        $ok = is_array($payload) ? Mailer::sendInvoiceEmail($payload) : false;

        $stmt = $db->prepare(
            'UPDATE email_outbox
             SET status = :status, attempts = attempts + 1, processed_at = NOW(6)
             WHERE id = :id'
        );
        $stmt->execute([
            ':status' => $ok ? 'SENT' : 'FAILED',
            ':id'     => (int) $row['id'],
        ]);
        $db->commit();
    } catch (Throwable $e) {
        if ($db->inTransaction()) {
            $db->rollBack();
        }
        fwrite(STDERR, $e->getMessage() . PHP_EOL);
        if ($once) {
            exit(1);
        }
        usleep(200000);
    }
}
