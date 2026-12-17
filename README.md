# Cross Backlinks

**Cross Backlinks** is a plugin for [Zim Desktop Wiki](https://zim-wiki.org/) that displays incoming links to the current page from other notebooks.

Zim's built-in BackLinks plugin shows links within the current notebook. Cross Backlinks complements it by finding links from other selected notebooks.

## Features

- **Cross-notebook backlinks** — find references to the current page in other notebooks.
- **Notebook selection** — choose which notebooks to include in the search.
- **Persistent index** — store scanned pages and backlinks in a local SQLite database.
- **Incremental scanning** — only rescan pages that have changed since the previous scan.
- **Background scanning** — update the index without blocking the main interface.
- **Link counts** — display each source page once, with the number of links it contains to the target page.
- **Deleted-page references** — preserve incoming links to deleted pages, making broken links discoverable.
- **Error recovery** — retain previously indexed results when a page cannot be scanned.
- **Update information** — view the last successful scan time and any scanning errors for each selected notebook.

## Installation

1. Download or clone this repository.
2. Copy the `cross_backlinks` directory into your Zim plugins directory:

   ```text
   ~/.local/share/zim/plugins/cross_backlinks/
   ```

3. Make sure the plugin files are directly inside this directory, including `__init__.py`.
4. Restart Zim.
5. Open **Preferences → Plugins** and enable **Cross Backlinks**.

## Usage

After enabling the plugin:

1. Open a page in Zim.
2. Open the **Cross Backlinks** side pane.
3. Click **Select notebooks…** to choose the notebooks that should be scanned.
4. The plugin will build or update its index in the background.
5. Incoming links from the selected notebooks will appear in the **External Links** list.

Each source page is displayed only once, even if it contains multiple links to the current page. The number in parentheses indicates the number of links.

The **Updates** button opens a window showing the last successful scan time and any errors for the selected notebooks.

## Indexing and data storage

The plugin maintains its own SQLite database:

```text
~/.local/share/zim/plugins/cross_backlinks/backlinks.db
```

The database stores the scanning state and indexed links. It is separate from Zim's own notebook indexes.

Scanning is incremental: unchanged pages are skipped. When a notebook is added to the selection, it is scanned for the first time. When a notebook is removed, its source data is removed from the plugin's index.

Incoming links to pages that have been deleted are retained, so references to missing pages can still be found.

## Requirements

- [Zim Desktop Wiki](https://zim-wiki.org/)
- Python 3
- GTK 3 (provided by the Zim environment)
- SQLite (Python standard library)

## Compatibility

Developed and tested with Zim 0.77.2 on Linux.

## Author

Nick

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
