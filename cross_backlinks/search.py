# -*- coding: utf-8 -*-

"""
Cross Backlinks — поиск ссылок.

Позволяет:
- находить ссылки в одной странице;
- находить обратные ссылки на заданную страницу;
- группировать повторные ссылки из одной заметки.
"""

from urllib.parse import unquote

from zim.notebook import Path, HRef
from zim.parse.links import link_type, is_interwiki_re


def normalize_page(name):
    return str(name).casefold()


def extract_page_links(
    notebook,
    source_key,
    source_path,
    tree,
    selected_keys
):
    """
    Извлекает все ссылки из одной страницы.

    Учитываются:
    - interwiki-ссылки на выбранные блокноты;
    - обычные внутренние ссылки в текущем блокноте.

    Результат:
        [
            {
                'target_notebook': 'refl',
                'target_page': 'Текущая работа:...',
                'count': 3
            }
        ]
    """

    selected_keys = {
        key.casefold()
        for key in selected_keys
    }

    found = {}

    for element in tree._etree.iter():

        href = element.attrib.get('href')

        if not href:
            continue

        kind = link_type(href)

        target_key = None
        target_page = None

        if kind == 'interwiki':

            match = is_interwiki_re.match(href)

            if not match:
                continue

            target_key = match.group(1).casefold()
            target_page = unquote(match.group(2))


        elif kind == 'page':

            # Обычная внутренняя ссылка ведёт
            # в тот же блокнот, в котором находится страница.

            target_key = source_key.casefold()

            if target_key not in selected_keys:
                continue

            href_obj = HRef.new_from_wiki_link(href)

            resolved = notebook.pages.resolve_link(
                source_path,
                href_obj
            )

            if resolved is None:
                continue

            target_page = resolved.name

        else:
            continue

        if not target_page:
            continue

        normalized = normalize_page(target_page)
        key = (target_key, normalized)

        if key not in found:
            found[key] = {
                'target_notebook': target_key,
                'target_page': target_page,
                'count': 0,
            }

        found[key]['count'] += 1

    return list(found.values())


def find_backlinks(target_notebook, target_page, source_notebooks):
    """
    Ищет обратные ссылки на страницу.

    source_notebooks — список пар (interwiki_key, notebook).

    Каждая исходная страница выводится один раз.
    Количество ссылок учитывается отдельно.
    """

    target_key = target_notebook.interwiki.casefold()
    target_name = normalize_page(target_page.name)

    selected_keys = [
        key for key, notebook in source_notebooks
    ]

    results = {}

    for source_key, notebook in source_notebooks:

        for record in notebook.pages.walk():

            source_path = Path(record.name)

            try:

                page = notebook.get_page(source_path)
                tree = page.get_parsetree()

                if tree is None:
                    continue

                links = extract_page_links(
                    notebook,
                    source_key,
                    source_path,
                    tree,
                    selected_keys
                )

                for link in links:

                    if (
                        link['target_notebook'] != target_key
                        or normalize_page(link['target_page'])
                        != target_name
                    ):
                        continue

                    key = (source_key, record.name)

                    if key not in results:
                        results[key] = {
                            'notebook': notebook.name,
                            'page': record.name,
                            'count': 0,
                        }

                    results[key]['count'] += link['count']

            except Exception:
                continue

    return list(results.values())
