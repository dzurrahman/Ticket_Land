<?php

declare(strict_types=1);

namespace App\Controllers;

use App\Core\Controller;
use App\Core\Database;
use App\Core\Env;
use App\Models\Category;
use App\Models\Event;

class HomeController extends Controller
{
    public function index(): void
    {
        $categoryModel = new Category();
        $eventModel = new Event();

        $categories = $categoryModel->getAll();
        $events = $eventModel->getAllActive();

        $heroEvent = null;
        $recommendedEvents = [];

        foreach ($events as $ev) {
            if ((int) $ev['is_hero'] === 1 && $heroEvent === null) {
                $heroEvent = $ev;
            }
            if ((int) $ev['is_featured'] === 1 && count($recommendedEvents) < 3) {
                $recommendedEvents[] = $ev;
            }
        }

        if ($heroEvent === null && !empty($events)) {
            $heroEvent = $events[0];
        }

        if (count($recommendedEvents) < 3) {
            foreach ($events as $ev) {
                $already = false;
                foreach ($recommendedEvents as $rec) {
                    if ((int) $rec['id'] === (int) $ev['id']) {
                        $already = true;
                        break;
                    }
                }
                if (!$already) {
                    $recommendedEvents[] = $ev;
                }
                if (count($recommendedEvents) >= 3) {
                    break;
                }
            }
        }

        $this->view('home/index', [
            'categories'        => $categories,
            'events'            => $events,
            'heroEvent'         => $heroEvent,
            'recommendedEvents' => $recommendedEvents,
            'customer'          => $_SESSION['customer'] ?? null,
            'csrfToken'         => self::csrfToken(),
        ]);
    }

    public function eventsApi(): void
    {
        $cacheEnabled = Env::get('CATALOG_CACHE', '0') === '1';
        $cacheFile = Env::get('CATALOG_CACHE_FILE', sys_get_temp_dir() . '/ticketland_events_api.json');
        $ttl = max(1, (int) Env::get('CATALOG_TTL', '30'));

        if ($cacheEnabled && is_file($cacheFile) && (time() - (int) filemtime($cacheFile)) < $ttl) {
            $cached = file_get_contents($cacheFile);
            if ($cached !== false) {
                header('Content-Type: application/json; charset=utf-8');
                header('X-Catalog-Cache: HIT');
                echo $cached;
                return;
            }
        }

        $categoryModel = new Category();
        $eventModel = new Event();

        $events = $eventModel->getAllActive();
        $categoryId = isset($_GET['category_id']) && is_numeric($_GET['category_id']) ? (int) $_GET['category_id'] : null;
        $q = isset($_GET['q']) ? trim(strtolower((string) $_GET['q'])) : '';

        if ($categoryId !== null) {
            $events = array_values(array_filter($events, static fn(array $e): bool => (int) $e['category_id'] === $categoryId));
        }

        if ($q !== '') {
            $events = array_values(array_filter($events, static function (array $e) use ($q): bool {
                $hay = strtolower(($e['nama'] ?? '') . ' ' . ($e['penyelenggara'] ?? '') . ' ' . ($e['kota'] ?? '') . ' ' . ($e['venue'] ?? '') . ' ' . ($e['kode'] ?? ''));
                return str_contains($hay, $q);
            }));
        }

        $payload = [
            'ok'         => true,
            'categories' => $categoryModel->getAll(),
            'events'     => $events,
        ];

        if ($cacheEnabled) {
            $json = json_encode($payload, JSON_UNESCAPED_UNICODE);
            if ($json !== false) {
                file_put_contents($cacheFile, $json, LOCK_EX);
                header('Content-Type: application/json; charset=utf-8');
                header('X-Catalog-Cache: MISS');
                echo $json;
                return;
            }
        }

        $this->json($payload);
    }

    public function health(): void
    {
        try {
            $pdo = Database::getInstance();
            $dbName = (string) $pdo->query('SELECT DATABASE()')->fetchColumn();
            $this->json([
                'status'   => 'ok',
                'app'      => 'Ticket Land',
                'database' => [
                    'status' => 'up',
                    'name'   => $dbName,
                ],
            ]);
        } catch (\Throwable $e) {
            $this->json([
                'status'   => 'error',
                'app'      => 'Ticket Land',
                'database' => [
                    'status'  => 'down',
                    'message' => 'Database unreachable',
                ],
            ], 503);
        }
    }
}
