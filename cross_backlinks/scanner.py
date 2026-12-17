# -*- coding: utf-8 -*-

"""
Cross Backlinks — scanner.

Первоначальное и инкрементальное сканирование
выбранных блокнотов Zim.

Поддерживаются два режима:
- синхронный: scan_all(), scan_notebook();
- пошаговый: scan_all_iter(), scan_notebook_iter().

Пошаговый режим предназначен для выполнения
через главный цикл GTK.
"""

from zim.notebook import Path

from .search import extract_page_links


class CrossBacklinksScanner:

    def __init__(self, database, notebooks):

        """
        database — объект BacklinksDatabase.

        notebooks — словарь:
            {
                'diar': notebook_object,
                'refl': notebook_object,
                'outp': notebook_object
            }
        """

        self.database = database

        self.notebooks = {
            key.casefold(): notebook
            for key, notebook in notebooks.items()
        }

        self.selected_keys = set(self.notebooks)

    # =========================================================
    # Синхронное сканирование всех блокнотов
    # =========================================================

    def scan_all(self):

        iterator = self.scan_all_iter()

        while True:
            try:
                next(iterator)
            except StopIteration as result:
                return result.value

    # =========================================================
    # Пошаговое сканирование всех блокнотов
    # =========================================================

    def scan_all_iter(self, notebook_keys=None):

        """
        Пошаговое сканирование всех блокнотов
        или указанного подмножества.

        self.notebooks и self.selected_keys при этом
        сохраняют полный список выбранных блокнотов.
        """

        if notebook_keys is None:
            keys = list(self.notebooks)
        else:
            keys = [
                key.casefold()
                for key in notebook_keys
                if key.casefold() in self.notebooks
            ]

        results = []

        for key in keys:

            result = yield from self.scan_notebook_iter(key)

            results.append(result)

        return results

    # =========================================================
    # Синхронное сканирование одного блокнота
    # =========================================================

    def scan_notebook(self, notebook_key):

        iterator = self.scan_notebook_iter(notebook_key)

        while True:
            try:
                next(iterator)
            except StopIteration as result:
                return result.value

    # =========================================================
    # Пошаговое сканирование одного блокнота
    # =========================================================

    def scan_notebook_iter(self, notebook_key):

        notebook_key = notebook_key.casefold()

        if notebook_key not in self.notebooks:
            raise KeyError(
                'Блокнот не зарегистрирован: ' + notebook_key
            )

        notebook = self.notebooks[notebook_key]

        result = {
            'notebook_key': notebook_key,
            'updated': 0,
            'skipped': 0,
            'removed': 0,
            'errors': [],
            'success': False,
        }

        self.database.start_scan(notebook_key)

        # -----------------------------------------------------
        # 1. Актуализация индекса Zim
        # -----------------------------------------------------

        try:

            for step in notebook.index.check_and_update_iter():
                yield

            # Получаем актуальный список страниц.
            records = list(notebook.pages.walk())

        except Exception as error:

            message = (
                'Ошибка обновления индекса Zim: '
                + repr(error)
            )

            result['errors'].append(message)

            self.database.set_scan_error(
                notebook_key,
                message
            )

            return result

        # -----------------------------------------------------
        # 2. Получаем ранее просканированные страницы
        # -----------------------------------------------------

        previous = {
            item['page_name']: item
            for item in self.database.get_scanned_pages(
                notebook_key
            )
        }

        current_names = set()

        # -----------------------------------------------------
        # 3. Обрабатываем страницы
        # -----------------------------------------------------

        for record in records:

            page_name = record.name
            current_names.add(page_name)

            mtime = record.mtime

            old = previous.get(page_name)

            # Если страница уже сканировалась
            # и её mtime не изменился — пропускаем.

            if old is not None:

                old_mtime = old['mtime']

                if self._same_mtime(old_mtime, mtime):

                    result['skipped'] += 1

                    yield
                    continue

            # -------------------------------------------------
            # Изменившаяся или новая страница
            # -------------------------------------------------

            try:

                source_path = Path(page_name)

                if not record.hascontent:

                    # Страница существует, но содержимого нет.
                    links = []

                else:

                    page = notebook.get_page(source_path)
                    tree = page.get_parsetree()

                    if tree is None:
                        raise RuntimeError(
                            'Страница имеет содержимое, '
                            'но get_parsetree() вернул None'
                        )

                    links = extract_page_links(
                        notebook,
                        notebook_key,
                        source_path,
                        tree,
                        self.selected_keys
                    )

                # Одной транзакцией:
                # - заменяем старые ссылки;
                # - записываем новые;
                # - сохраняем mtime.

                self.database.replace_page(
                    notebook_key,
                    page_name,
                    mtime,
                    links
                )

                result['updated'] += 1

            except Exception as error:

                message = (
                    f'{page_name}: {error!r}'
                )

                result['errors'].append(message)

                # Старые ссылки и старый mtime
                # остаются в базе.

            # Отдаём управление GTK после каждой страницы.
            yield

        # -----------------------------------------------------
        # 4. Удаляем исчезнувшие страницы
        # -----------------------------------------------------

        old_names = set(previous)

        deleted_names = old_names - current_names

        for page_name in deleted_names:

            try:

                self.database.remove_scanned_page(
                    notebook_key,
                    page_name
                )

                result['removed'] += 1

            except Exception as error:

                result['errors'].append(
                    f'Удаление {page_name}: {error!r}'
                )

            yield

        # -----------------------------------------------------
        # 5. Завершение сканирования
        # -----------------------------------------------------

        if result['errors']:

            self.database.set_scan_error(
                notebook_key,
                '\n'.join(result['errors'])
            )

        else:

            self.database.set_scan_success(notebook_key)
            result['success'] = True

        return result

    # =========================================================
    # Сравнение времени
    # =========================================================

    @staticmethod
    def _same_mtime(old_mtime, new_mtime):

        if old_mtime is None or new_mtime is None:
            return old_mtime is None and new_mtime is None

        return float(old_mtime) == float(new_mtime)
