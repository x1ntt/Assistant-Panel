"""Reproduce Typecho's pre-plugin HTML 500 and verify early SQLite lock waiting.

Uses only a disposable database, official local Typecho sources and local PHP.
"""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--php", type=Path, required=True)
    parser.add_argument("--php-ini", type=Path, required=True)
    parser.add_argument("--typecho", type=Path, required=True)
    args = parser.parse_args()
    bootstrap = Path(__file__).with_name("bootstrap.php").resolve()
    php_code = r'''
require $argv[1];
bootTypecho($argv[2]);
$db = new \Typecho\Db($argv[3], 'test_');
$db->addServer(['file' => $argv[4]], \Typecho\Db::READ | \Typecho\Db::WRITE);
try {
    if ($argv[5] === 'wait') {
        foreach ([\Typecho\Db::READ, \Typecho\Db::WRITE] as $operation) {
            $connection = $db->selectDb($operation);
            if ($connection instanceof \SQLite3) {
                $connection->busyTimeout(3000);
            } elseif ($connection instanceof \PDO) {
                $connection->exec('PRAGMA busy_timeout = 3000');
            }
        }
    }
    // Equivalent to Typecho reading blog options before the plugin is loaded.
    $row = $db->fetchRow($db->query('SELECT value FROM test_options'));
    if ($row['value'] !== 'local-test') { throw new \RuntimeException('Bad fixture'); }
    echo 'bootstrap read passed';
} catch (\Throwable $error) {
    \Typecho\Common::error($error);
}
'''
    with tempfile.TemporaryDirectory(prefix="pav2-bootstrap-lock-") as directory:
        database = Path(directory) / "local.db"
        with closing(sqlite3.connect(database)) as initial, initial:
            initial.execute("CREATE TABLE test_options (value TEXT)")
            initial.execute("INSERT INTO test_options VALUES ('local-test')")
        for adapter, mode in [("SQLite", "default"), ("SQLite", "wait"), ("Pdo_SQLite", "wait")]:
            writer = sqlite3.connect(database, check_same_thread=False)
            writer.execute("BEGIN EXCLUSIVE")
            release = threading.Timer(0.4, writer.rollback)
            release.start()
            started = time.monotonic()
            try:
                result = subprocess.run([
                    str(args.php.resolve()), "-c", str(args.php_ini.resolve()),
                    "-d", "display_errors=0", "-d", "log_errors=1", "-r", php_code,
                    str(bootstrap), str(args.typecho.resolve()), adapter, str(database), mode,
                ], capture_output=True, timeout=10)
                elapsed = time.monotonic() - started
            finally:
                release.join()
                writer.close()
            if mode == "default":
                assert result.returncode != 0 and b"Database Query Error" in result.stdout
                print(f"{adapter}: reproduced HTML 500, bytes={len(result.stdout)}")
            else:
                assert result.returncode == 0 and result.stdout == b"bootstrap read passed", result.stderr
                assert elapsed >= 0.3, "Read must wait for the writer to release its lock"
                print(f"{adapter}: early read succeeded after lock release")


if __name__ == "__main__":
    main()
