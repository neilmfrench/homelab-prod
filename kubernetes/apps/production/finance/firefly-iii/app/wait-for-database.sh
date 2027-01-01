#!/bin/sh
until php -r '
  try {
    $dsn = "mysql:host=" . getenv("DB_HOST") . ";port=" . getenv("DB_PORT");
    $db = new PDO($dsn, getenv("DB_USERNAME"), getenv("DB_PASSWORD"), [PDO::ATTR_TIMEOUT => 5]);
    $db->query("SELECT 1");
  } catch (Throwable $e) {
    echo "  [!] Waiting for the database: ", $e->getMessage(), PHP_EOL;
    exit(1);
  }
'; do
  sleep 5
done
echo "  [i] Database accepts logins."
