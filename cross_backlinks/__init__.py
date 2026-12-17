# -*- coding: utf-8 -*-

"""
Cross Backlinks — межблочные обратные ссылки.
"""

from zim.plugins import PluginClass
from zim.gui.widgets import RIGHT_PANE, PANE_POSITIONS

from .gui import CrossBacklinksPageViewExtension


class CrossBacklinksPlugin(PluginClass):

    plugin_info = {
        'name': _('Cross Backlinks'),
        'description': _(
            'Shows backlinks from selected notebooks '
            'to the current page.'
        ),
        'author': 'Nick',
    }

    plugin_preferences = (
        (
            'pane',
            'choice',
            _('Position in the window'),
            RIGHT_PANE,
            PANE_POSITIONS,
        ),
        (
            'selected_notebooks',
            'string',
            None,
            ('diar', 'refl', 'outp'),
        ),
    )
