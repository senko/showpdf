# showpdf

A keyboard-only PDF viewer for Linux and Wayland. The undecorated window
shows one whole page, centered against black. Resizing the window refits
the current page. Clicks and scrolling have no effect.

## Build and run

Install Rust 1.92 or newer, pkg-config, GTK 4 development files and the
Poppler GLib runtime (`libpoppler-glib.so.8`). On Debian 13, with Rust
already installed, the system packages are `build-essential pkg-config
libgtk-4-dev libpoppler-glib8t64`.

```sh
cargo build --release --locked
./target/release/showpdf document.pdf
```

Pass one local PDF file. Errors are printed to the terminal. There is no
password prompt for encrypted files.

| Key | Action |
| --- | --- |
| Left, Up, Page Up | Previous page |
| Right, Down, Page Down | Next page |
| Home | First page |
| End | Last page |
| Escape, q | Quit |

Navigation stops at the first and last pages.

## Tests

```sh
cargo test --locked
cargo build --locked
python3 tests/e2e.py
```

The end-to-end test needs Python 3.10+, Pillow and ReportLab
(`python3-pil` and `python3-reportlab` on Debian). It creates a temporary
three-page PDF, launches the viewer on a private Wayland test display,
sends keyboard, pointer and resize events, and compares the rendered pixels
to the expected pages and margins. No desktop session is needed.

To test a release build, run `python3 tests/e2e.py target/release/showpdf`.

## License

showpdf is licensed under the [GNU General Public License](LICENSE), version 2
or version 3, at your choice.
