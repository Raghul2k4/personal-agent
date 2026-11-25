# Changelog

All notable changes are recorded here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- Initial repository structure with npm workspaces for `apps/desktop` and
  `packages/contracts`, and an editable Python package in `apps/agent`.
- Tauri 2 desktop shell with React 19, TypeScript, Tailwind 4, shadcn-style
  `Button` primitive, ESLint, and a `get_status` native command.
- Python runtime skeleton with a health probe, pytest smoke tests, and Ruff config.
- Project docs: `README.md`, `ARCHITECTURE.md`, `PLAN.md`, `ROADMAP.md`,
  `SECURITY.md`, `.env.example`, `.gitignore`, and `scripts/check.ps1`.

### Fixed

- Vite dev server could not resolve the `@/` import alias, which TypeScript resolved
  correctly. Added the matching Vite alias.
