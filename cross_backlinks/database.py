# -*- coding: utf-8 -*-

"""
Cross Backlinks — database module.

Хранит:
- выбранные блокноты;
- сведения о просканированных страницах;
- найденные обратные ссылки;
- состояние сканирования.

Обновление одной страницы выполняется атомарно:
старые ссылки удаляются, новые записываются,
mtime сохраняется в одной транзакции.
"""

import os
import sqlite3
import time


PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.path.join(PLUGIN_DIR, 'backlinks.db')


class BacklinksDatabase:

    def __init__(self, path=DATABASE_PATH):
        self.path = path

        directory = os.path.dirname(os.path.abspath(path))
        os.makedirs(directory, exist_ok=True)

        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row

        self.connection.execute('PRAGMA foreign_keys = ON')
        self.connection.execute('PRAGMA busy_timeout = 5000')

        self._create_tables()

    # =========================================================
    # Создание структуры
    # =========================================================

    def _create_tables(self):

        with self.connection:
            self.connection.executescript("""

                CREATE TABLE IF NOT EXISTS notebooks (
                    notebook_key TEXT PRIMARY KEY,
                    notebook_name TEXT NOT NULL,
                    notebook_uri TEXT
                );

                CREATE TABLE IF NOT EXISTS scanned_pages (
                    notebook_key TEXT NOT NULL,
                    page_name TEXT NOT NULL,
                    mtime REAL,
                    scanned_at REAL NOT NULL,

                    PRIMARY KEY (notebook_key, page_name),

                    FOREIGN KEY (notebook_key)
                        REFERENCES notebooks(notebook_key)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS backlinks (
                    id INTEGER PRIMARY KEY,

                    source_notebook TEXT NOT NULL,
                    source_page TEXT NOT NULL,

                    target_notebook TEXT NOT NULL,
                    target_page TEXT NOT NULL,

                    link_count INTEGER NOT NULL DEFAULT 1,

                    UNIQUE (
                        source_notebook,
                        source_page,
                        target_notebook,
                        target_page
                    ),

                    FOREIGN KEY (source_notebook)
                        REFERENCES notebooks(notebook_key)
                        ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_backlinks_target
                ON backlinks (
                    target_notebook,
                    target_page
                );

                CREATE INDEX IF NOT EXISTS idx_backlinks_source
                ON backlinks (
                    source_notebook,
                    source_page
                );

                CREATE TABLE IF NOT EXISTS scan_status (
                    notebook_key TEXT PRIMARY KEY,
                    last_success REAL,
                    last_error TEXT,
                    scan_started REAL,

                    FOREIGN KEY (notebook_key)
                        REFERENCES notebooks(notebook_key)
                        ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );

            """)

        # Миграция старой таблицы scan_status:
        columns = {
            row['name']
            for row in self.connection.execute(
                'PRAGMA table_info(scan_status)'
            )
        }

        if 'scan_started' not in columns:
            with self.connection:
                self.connection.execute("""
                    ALTER TABLE scan_status
                    ADD COLUMN scan_started REAL
                """)

    # =========================================================
    # Блокноты
    # =========================================================

    def set_notebooks(self, notebooks):
        """
        Синхронизирует список блокнотов.

        notebooks:
        [
            {
                'key': 'diar',
                'name': '2 Дневник',
                'uri': 'file:///...'
            }
        ]

        Возвращает:
            {'added': [...], 'removed': [...]}
        """

        new_keys = {item['key'] for item in notebooks}

        with self.connection:

            old_rows = self.connection.execute(
                'SELECT notebook_key FROM notebooks'
            ).fetchall()

            old_keys = {
                row['notebook_key']
                for row in old_rows
            }

            removed = old_keys - new_keys

            for key in removed:
                self.connection.execute(
                    'DELETE FROM notebooks WHERE notebook_key=?',
                    (key,)
                )

            for item in notebooks:
                self.connection.execute("""
                    INSERT INTO notebooks (
                        notebook_key,
                        notebook_name,
                        notebook_uri
                    )
                    VALUES (?, ?, ?)
                    ON CONFLICT(notebook_key) DO UPDATE SET
                        notebook_name=excluded.notebook_name,
                        notebook_uri=excluded.notebook_uri
                """, (
                    item['key'],
                    item['name'],
                    item.get('uri')
                ))

                self.connection.execute("""
                    INSERT OR IGNORE INTO scan_status (
                        notebook_key
                    )
                    VALUES (?)
                """, (item['key'],))

        return {
            'added': sorted(new_keys - old_keys),
            'removed': sorted(removed),
        }

    def get_notebooks(self):
        rows = self.connection.execute("""
            SELECT notebook_key, notebook_name, notebook_uri
            FROM notebooks
            ORDER BY notebook_name
        """).fetchall()

        return [dict(row) for row in rows]

    # =========================================================
    # Страницы
    # =========================================================

    def get_page_mtime(self, notebook_key, page_name):

        row = self.connection.execute("""
            SELECT mtime
            FROM scanned_pages
            WHERE notebook_key=? AND page_name=?
        """, (notebook_key, page_name)).fetchone()

        return row['mtime'] if row else None

    def get_scanned_pages(self, notebook_key):

        rows = self.connection.execute("""
            SELECT page_name, mtime, scanned_at
            FROM scanned_pages
            WHERE notebook_key=?
            ORDER BY page_name
        """, (notebook_key,)).fetchall()

        return [dict(row) for row in rows]

    def save_scanned_page(
        self,
        notebook_key,
        page_name,
        mtime
    ):
        """
        Сохраняет время сканирования страницы.

        Для обычного обновления предпочтительнее
        использовать replace_page(), которая сохраняет
        ссылки и mtime атомарно.
        """

        with self.connection:
            self.connection.execute("""
                INSERT INTO scanned_pages (
                    notebook_key,
                    page_name,
                    mtime,
                    scanned_at
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(notebook_key, page_name) DO UPDATE SET
                    mtime=excluded.mtime,
                    scanned_at=excluded.scanned_at
            """, (
                notebook_key,
                page_name,
                mtime,
                time.time()
            ))

    def remove_scanned_page(self, notebook_key, page_name):
        """Удаляет страницу и все её исходящие ссылки."""

        with self.connection:
            self.connection.execute("""
                DELETE FROM backlinks
                WHERE source_notebook=? AND source_page=?
            """, (notebook_key, page_name))

            self.connection.execute("""
                DELETE FROM scanned_pages
                WHERE notebook_key=? AND page_name=?
            """, (notebook_key, page_name))

    # =========================================================
    # Обратные ссылки
    # =========================================================

    def replace_page(
        self,
        source_notebook,
        source_page,
        mtime,
        links
    ):
        """
        Атомарно заменяет ссылки одной страницы
        и сохраняет её mtime.

        links:
        [
            {
                'target_notebook': 'refl',
                'target_page': 'Текущая работа:...',
                'count': 3
            }
        ]
        """

        now = time.time()

        with self.connection:

            self.connection.execute("""
                DELETE FROM backlinks
                WHERE source_notebook=? AND source_page=?
            """, (source_notebook, source_page))

            for link in links:

                count = int(link['count'])

                if count <= 0:
                    continue

                self.connection.execute("""
                    INSERT INTO backlinks (
                        source_notebook,
                        source_page,
                        target_notebook,
                        target_page,
                        link_count
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    source_notebook,
                    source_page,
                    link['target_notebook'],
                    link['target_page'],
                    count
                ))

            self.connection.execute("""
                INSERT INTO scanned_pages (
                    notebook_key,
                    page_name,
                    mtime,
                    scanned_at
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(notebook_key, page_name) DO UPDATE SET
                    mtime=excluded.mtime,
                    scanned_at=excluded.scanned_at
            """, (
                source_notebook,
                source_page,
                mtime,
                now
            ))

    def replace_page_backlinks(
        self,
        source_notebook,
        source_page,
        links
    ):
        """
        Совместимость со старым тестом.

        Заменяет только ссылки, без изменения mtime.
        """

        with self.connection:

            self.connection.execute("""
                DELETE FROM backlinks
                WHERE source_notebook=? AND source_page=?
            """, (source_notebook, source_page))

            for link in links:

                count = int(link['count'])

                if count <= 0:
                    continue

                self.connection.execute("""
                    INSERT INTO backlinks (
                        source_notebook,
                        source_page,
                        target_notebook,
                        target_page,
                        link_count
                    )
                    VALUES (?, ?, ?, ?, ?)
                """, (
                    source_notebook,
                    source_page,
                    link['target_notebook'],
                    link['target_page'],
                    count
                ))

    def get_backlinks(self, target_notebook, target_page):

        rows = self.connection.execute("""
            SELECT
                source_notebook,
                source_page,
                link_count
            FROM backlinks
            WHERE target_notebook=? AND target_page=?
            ORDER BY source_notebook, source_page
        """, (target_notebook, target_page)).fetchall()

        return [dict(row) for row in rows]

    # =========================================================
    # Состояние сканирования
    # =========================================================

    def start_scan(self, notebook_key):
        """Отмечает начало обновления блокнота."""

        with self.connection:
            self.connection.execute("""
                UPDATE scan_status
                SET scan_started=?, last_error=NULL
                WHERE notebook_key=?
            """, (time.time(), notebook_key))

    def set_scan_success(self, notebook_key):
        """
        Фиксирует успешное завершение сканирования.
        """

        now = time.time()

        with self.connection:
            self.connection.execute("""
                UPDATE scan_status
                SET last_success=?,
                    last_error=NULL,
                    scan_started=NULL
                WHERE notebook_key=?
            """, (now, notebook_key))

    def set_scan_error(self, notebook_key, error):
        """Сохраняет ошибку, не меняя время последнего успеха."""

        with self.connection:
            self.connection.execute("""
                UPDATE scan_status
                SET last_error=?,
                    scan_started=NULL
                WHERE notebook_key=?
            """, (str(error), notebook_key))

    def get_scan_status(self, notebook_key):

        row = self.connection.execute("""
            SELECT
                last_success,
                last_error,
                scan_started
            FROM scan_status
            WHERE notebook_key=?
        """, (notebook_key,)).fetchone()

        return dict(row) if row else None

    # =========================================================
    # Служебные методы
    # =========================================================

    def clear_notebook(self, notebook_key):
        """
        Удаляет результаты сканирования блокнота,
        сохраняя его регистрацию.
        """

        with self.connection:

            self.connection.execute("""
                DELETE FROM backlinks
                WHERE source_notebook=?
            """, (notebook_key,))

            self.connection.execute("""
                DELETE FROM scanned_pages
                WHERE notebook_key=?
            """, (notebook_key,))

            self.connection.execute("""
                UPDATE scan_status
                SET last_success=NULL,
                    last_error=NULL,
                    scan_started=NULL
                WHERE notebook_key=?
            """, (notebook_key,))

    def close(self):
        self.connection.close()
