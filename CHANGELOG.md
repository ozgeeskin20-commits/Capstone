# Changelog

This project follows the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) structure.

## [Unreleased]

### Added

- Dashboard language switch (`Türkçe | English`) in the sidebar. Turkish remains the default; English is a display-only translation layer (`src/i18n.py`, `src/translations_en.py`) that also converts number formats. The choice is kept in the URL (`?lang=English`).
