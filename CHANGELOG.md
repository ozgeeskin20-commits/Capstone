# Changelog

This project follows the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) structure.

## [Unreleased]

### Fixed

- EV charging page-transition animation stopped after the first two page changes; it now re-mounts when Streamlit re-creates its component frame.

### Added

- Top navigation header: brand, `Türkçe | English` switch and horizontal page tabs in a sticky full-width bar replace the left sidebar menu (the sidebar now only holds developer-mode tools). Softer card styling.
- Dashboard language switch (`Türkçe | English`) in the sidebar. Turkish remains the default; English is a display-only translation layer (`src/i18n.py`, `src/translations_en.py`) that also converts number formats. The choice is kept in the URL (`?lang=English`).
