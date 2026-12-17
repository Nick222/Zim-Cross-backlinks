# -*- coding: utf-8 -*-

"""
Cross Backlinks — GUI.
"""

import time
from datetime import datetime

from gi.repository import GObject, Gtk
from html import escape

from zim.gui.pageview import PageViewExtension
from zim.gui.widgets import WindowSidePaneWidget
from zim.notebook import build_notebook
from zim.notebook.info import get_notebook_list

from .database import BacklinksDatabase
from .scanner import CrossBacklinksScanner


# Временный интервал обновления: один час.
# Позже вынесем его в настройки плагина.
SCAN_INTERVAL = 60 * 60


class CrossBacklinksPageViewExtension(PageViewExtension):

    def __init__(self, plugin, pageview):

        PageViewExtension.__init__(
            self,
            plugin,
            pageview
        )

        self.plugin = plugin

        self.notebook_infos = {
            info.interwiki.casefold(): info
            for info in get_notebook_list()
            if info.interwiki
        }

        # Постоянная база
        self.database = BacklinksDatabase()

        selected_keys = {
            key.casefold()
            for key in self.plugin.preferences['selected_notebooks']
        }

        self.database.set_notebooks([
            {
                'key': info.interwiki,
                'name': info.name,
                'uri': info.uri,
            }
            for info in get_notebook_list()
            if info.interwiki
            and info.interwiki.casefold() in selected_keys
        ])

        self.widget = CrossBacklinksWidget(
            self.navigation,
            self.database,
            self.notebook_infos,
            self.configure_notebooks
        )

        self.scan_iterator = None

        self.connectto(
            self.pageview,
            'page-changed'
        )

        # Сначала показываем уже сохранённые результаты.
        if self.pageview.page is not None:

            self.on_page_changed(
                self.pageview,
                self.pageview.page
            )

        self.add_sidepane_widget(
            self.widget,
            'pane'
        )

        self.connect_sidepane_preferences()
        
        # Запускаем проверку после завершения текущего
        # цикла обработки событий GTK.
        GObject.idle_add(
            self.start_background_scan,
            priority=GObject.PRIORITY_LOW
        )

    # ---------------------------------------------------------
    # Настройка реакции на изменение положения панели
    # ---------------------------------------------------------

    def connect_sidepane_preferences(self):

        preferences = self.plugin.preferences

        # Отключаем штатный обработчик PageViewExtension.
        self.disconnect_from(preferences)

        self._pane_position = preferences['pane']

        def on_preferences_changed(preferences):

            position = self.plugin.preferences['pane']

            # Изменился не параметр положения панели.
            if position == self._pane_position:
                return

            self._pane_position = position

            key = self.widget.__class__.__name__

            self._window.remove(self.widget)

            self._window.add_sidepane_widget(
                key,
                self.widget,
                position
            )

        # Подключаем собственный обработчик.
        sid = preferences.connect(
            'changed',
            on_preferences_changed
        )

        # Сохраняем ID для штатного удаления виджета.
        self._sidepane_widgets[self.widget] = sid

    # ---------------------------------------------------------
    # Изменение текущей страницы
    # ---------------------------------------------------------

    def on_page_changed(self, pageview, page):

        self.widget.set_page(
            pageview.notebook,
            page
        )

    # ---------------------------------------------------------
    # Настройка набора блокнотов
    # ---------------------------------------------------------

    def configure_notebooks(self, selected_keys):

        selected_keys = {
            key.casefold()
            for key in selected_keys
        }

        available_keys = set(self.notebook_infos)

        selected_keys &= available_keys

        current_keys = {
            item['notebook_key'].casefold()
            for item in self.database.get_notebooks()
        }

        if selected_keys == current_keys:
            return

        # Если сканирование уже выполняется, прерываем
        # его. Уже сохранённые результаты не потеряются:
        # сканирование инкрементальное.
        if self.scan_iterator is not None:
            self.scan_iterator.close()
            self.scan_iterator = None

        # Обновляем сведения о зарегистрированных блокнотах.
        self.notebook_infos = {
            info.interwiki.casefold(): info
            for info in get_notebook_list()
            if info.interwiki
        }

        # Сохраняем настройки.
        self.plugin.preferences['selected_notebooks'] = tuple(
            sorted(selected_keys)
        )

        # Синхронизируем базу.
        self.database.set_notebooks([
            {
                'key': info.interwiki,
                'name': info.name,
                'uri': info.uri,
            }
            for key, info in self.notebook_infos.items()
            if key in selected_keys
        ])

        self.widget.notebook_infos = self.notebook_infos

        if self.pageview.page is not None:
            self.widget.set_page(
                self.pageview.notebook,
                self.pageview.page
            )

        # Новые блокноты будут просканированы.
        GObject.idle_add(
            self.start_background_scan,
            priority=GObject.PRIORITY_LOW
        )

    # ---------------------------------------------------------
    # Определение блокнотов, которым пора обновиться
    # ---------------------------------------------------------

    def get_notebooks_to_scan(self):

        now = time.time()

        due_keys = []

        for item in self.database.get_notebooks():

            key = item['notebook_key'].casefold()

            status = self.database.get_scan_status(key)

            if not status or not status['last_success']:

                due_keys.append(key)
                continue

            elapsed = now - status['last_success']

            if elapsed >= SCAN_INTERVAL:
                due_keys.append(key)

        return due_keys

    # ---------------------------------------------------------
    # Запуск фонового сканирования
    # ---------------------------------------------------------

    def start_background_scan(self):

        try:

            due_keys = self.get_notebooks_to_scan()

            if not due_keys:
                return False

            # Создаём объекты всех выбранных блокнотов.
            # Это важно: сканировать будем только due_keys,
            # но scanner должен знать полный набор
            # выбранных блокнотов.

            notebooks = {}

            for item in self.database.get_notebooks():

                key = item['notebook_key'].casefold()

                info = self.notebook_infos.get(key)

                if info is None:
                    continue

                notebook, href = build_notebook(info)

                notebooks[key] = notebook

            scanner = CrossBacklinksScanner(
                self.database,
                notebooks
            )

            # Проверяем, что все блокноты, подлежащие
            # обновлению, действительно доступны.
            missing = [
                key
                for key in due_keys
                if key not in notebooks
            ]

            if missing:

                self.widget.status.set_text(
                    'Не удалось открыть блокноты: '
                    + ', '.join(missing)
                )

                self.widget.status.show()

                return False

            self.scan_iterator = scanner.scan_all_iter(
                due_keys
            )

            # Первый шаг выполняем в следующем idle-вызове.
            GObject.idle_add(
                self.scan_step,
                priority=GObject.PRIORITY_LOW
            )

        except Exception as error:

            self.scan_iterator = None

            self.widget.status.set_text(
                'Ошибка запуска сканирования: '
                + repr(error)
            )

            self.widget.status.show()

        return False

    # ---------------------------------------------------------
    # Один шаг фонового сканирования
    # ---------------------------------------------------------

    def scan_step(self):

        if self.scan_iterator is None:
            return False

        try:

            next(self.scan_iterator)

            # Генератор ещё не завершён.
            # GTK сможет обработать другие события.
            return True

        except StopIteration:

            self.scan_iterator = None

            # Обновляем время и результаты для текущей страницы.

            if self.pageview.page is not None:

                self.widget.set_page(
                    self.pageview.notebook,
                    self.pageview.page
                )

            return False

        except Exception as error:

            self.scan_iterator = None

            self.widget.status.set_text(
                'Ошибка фонового сканирования: '
                + repr(error)
            )

            self.widget.status.show()

            return False


# =============================================================
# Виджет боковой панели
# =============================================================

class CrossBacklinksWidget(
    Gtk.ScrolledWindow,
    WindowSidePaneWidget
):

    title = _('Ссылки извне')

    def __init__(
        self,
        opener,
        database,
        notebook_infos,
        configure_callback
    ):

        GObject.GObject.__init__(self)

        self.opener = opener
        self.database = database
        self.notebook_infos = notebook_infos
        self.configure_callback = configure_callback

        self.set_policy(
            Gtk.PolicyType.NEVER,
            Gtk.PolicyType.AUTOMATIC
        )

        self.set_shadow_type(Gtk.ShadowType.IN)

        # Колонки:
        # 0 — отображаемое название
        # 1 — ключ блокнота
        # 2 — имя страницы
        # 3 — количество ссылок

        self.store = Gtk.ListStore(
            str,
            str,
            str,
            int
        )

        self.treeview = Gtk.TreeView(
            model=self.store
        )

        renderer = Gtk.CellRendererText()

        column = Gtk.TreeViewColumn(
            None,
            renderer,
            markup=0
        )

        self.treeview.append_column(column)

        self.treeview.set_headers_visible(False)

        self.treeview.connect(
            'row-activated',
            self.on_row_activated
        )

        self.status = Gtk.Label()

        self.status.set_xalign(0)
        self.status.set_margin_start(8)
        self.status.set_margin_top(6)
        self.status.set_margin_bottom(6)

        self.status.set_no_show_all(True)

        self.box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL
        )

        self.buttons_box = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=6
        )

        self.buttons_box.set_margin_start(6)
        self.buttons_box.set_margin_end(6)
        self.buttons_box.set_margin_top(3)
        self.buttons_box.set_margin_bottom(3)

        self.configure_button = Gtk.Button(
            label='Выбрать блокноты…'
        )

        self.configure_button.connect(
            'clicked',
            self.on_configure_clicked
        )

        self.updates_button = Gtk.Button(
            label='Обновления'
        )

        self.updates_button.set_relief(
            Gtk.ReliefStyle.NORMAL
        )

        self.updates_button.connect(
            'clicked',
            self.on_updates_clicked
        )

        self.buttons_box.pack_start(
            self.configure_button,
            True,
            True,
            0
        )

        self.buttons_box.pack_start(
            self.updates_button,
            False,
            False,
            0
        )

        self.box.pack_start(
            self.buttons_box,
            False,
            False,
            0
        )

        self.box.pack_start(
            self.status,
            False,
            False,
            0
        )

        self.box.pack_start(
            self.treeview,
            True,
            True,
            0
        )

        self.add(self.box)

    def on_configure_clicked(self, button):

        dialog = Gtk.Dialog(
            title='Выбор блокнотов для поиска',
            transient_for=self.get_toplevel(),
            flags=Gtk.DialogFlags.MODAL
        )

        dialog.add_button(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL
        )

        dialog.add_button(
            Gtk.STOCK_OK,
            Gtk.ResponseType.OK
        )

        dialog.set_default_size(400, 450)

        content = dialog.get_content_area()

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(
            Gtk.PolicyType.NEVER,
            Gtk.PolicyType.AUTOMATIC
        )

        content.pack_start(
            scroll,
            True,
            True,
            6
        )

        list_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=4
        )

        list_box.set_margin_start(8)
        list_box.set_margin_end(8)
        list_box.set_margin_top(8)
        list_box.set_margin_bottom(8)

        scroll.add(list_box)

        selected_keys = {
            item['notebook_key'].casefold()
            for item in self.database.get_notebooks()
        }

        checkbuttons = {}

        for info in sorted(
            self.notebook_infos.values(),
            key=lambda info: info.name.casefold()
        ):

            key = info.interwiki.casefold()

            checkbutton = Gtk.CheckButton.new_with_label(
                '{} ({})'.format(
                    info.name,
                    info.interwiki
                )
            )

            checkbutton.set_active(
                key in selected_keys
            )

            list_box.pack_start(
                checkbutton,
                False,
                False,
                0
            )

            checkbuttons[key] = checkbutton

        dialog.show_all()

        response = dialog.run()

        new_selected_keys = None

        if response == Gtk.ResponseType.OK:

            new_selected_keys = {
                key
                for key, checkbutton in checkbuttons.items()
                if checkbutton.get_active()
            }

        dialog.destroy()

        self.show_all()

        if new_selected_keys is not None:

            GObject.idle_add(
                self.configure_callback,
                new_selected_keys
            )

    # ---------------------------------------------------------
    # Окно с информацией об обновлениях
    # ---------------------------------------------------------

    def on_updates_clicked(self, button):

        dialog = Gtk.Dialog(
            title='Состояние обновления блокнотов',
            transient_for=self.get_toplevel(),
            flags=Gtk.DialogFlags.MODAL
        )

        dialog.add_button(
            Gtk.STOCK_CLOSE,
            Gtk.ResponseType.CLOSE
        )

        dialog.set_default_size(450, 300)

        content = dialog.get_content_area()

        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=8
        )

        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_top(12)
        box.set_margin_bottom(12)

        content.pack_start(
            box,
            True,
            True,
            0
        )

        for item in self.database.get_notebooks():

            key = item['notebook_key']
            name = item['notebook_name']

            status = self.database.get_scan_status(key)

            if status and status['last_success']:

                updated = datetime.fromtimestamp(
                    status['last_success']
                ).strftime('%d.%m.%Y %H:%M')

            else:

                updated = 'нет данных'

            label = Gtk.Label(
                label='{}: {}'.format(name, updated)
            )

            label.set_xalign(0)

            box.pack_start(
                label,
                False,
                False,
                0
            )

            if status and status['last_error']:

                error_label = Gtk.Label(
                    label='Ошибка: {}'.format(
                        status['last_error']
                    )
                )

                error_label.set_xalign(0)
                error_label.set_line_wrap(True)

                box.pack_start(
                    error_label,
                    False,
                    False,
                    0
                )

        dialog.show_all()
        dialog.run()
        dialog.destroy()

    # # ---------------------------------------------------------
    # # Отображение времени последнего обновления
    # # ---------------------------------------------------------

    # def update_scan_status(self):

        # lines = [
            # 'Последнее обновление источников:'
        # ]

        # for item in self.database.get_notebooks():

            # key = item['notebook_key']
            # name = item['notebook_name']

            # status = self.database.get_scan_status(key)

            # if status and status['last_success']:

                # updated = datetime.fromtimestamp(
                    # status['last_success']
                # ).strftime('%d.%m.%Y %H:%M')

            # else:

                # updated = 'нет данных'

            # lines.append(
                # '{}: {}'.format(name, updated)
            # )

        # self.scan_status.set_text(
            # '\n'.join(lines)
        # )

    # ---------------------------------------------------------
    # Отображение обратных ссылок текущей страницы
    # ---------------------------------------------------------

    def set_page(self, notebook, page):

        self.store.clear()

        if page is None:

            self.status.set_text(
                'Выберите страницу'
            )

            self.set_info(_('Ссылки извне (0)'))

            return

        notebook_key = notebook.interwiki.casefold()

        backlinks = self.database.get_backlinks(
            notebook_key,
            page.name
        )

        backlinks = [
            item
            for item in backlinks
            if item['source_notebook'].casefold() != notebook_key
        ]

        for item in backlinks:

            source_key = item['source_notebook']
            source_page = item['source_page']
            count = item['link_count']

            notebook_info = self.notebook_infos.get(
                source_key.casefold()
            )

            notebook_name = (
                notebook_info.name
                if notebook_info is not None
                else source_key
            )

            display_name = (
                '<b>{}:</b> {} ({})'.format(
                    escape(notebook_name),
                    escape(source_page.replace(':', ' / ')),
                    count
                )
            )

            self.store.append((
                display_name,
                source_key,
                source_page,
                count
            ))

        count = len(backlinks)

        self.set_info(
            _('Ссылки извне ({})').format(count)
        )

    # ---------------------------------------------------------
    # Переход к исходной заметке
    # ---------------------------------------------------------

    def on_row_activated(self, treeview, path, column):

        model = treeview.get_model()
        item = model[path]

        source_key = item[1]
        source_page = item[2]

        notebook_info = self.notebook_infos.get(
            source_key.casefold()
        )

        if notebook_info is None:
            return

        self.opener.open_notebook(
            notebook_info,
            source_page
        )
