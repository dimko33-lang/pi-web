# Pi Web panel

Run `npm ci --ignore-scripts` and install the matching Playwright Chromium in a disposable copy. Use `npm test` for source checks and browser regression tests. Never run fixtures against a personal deployment. The runtime entry point is `server/main.ts`; the panel serves Chat at `/` and settings at `/profiles`. The deployment supplies site entry, account catalogs and scoped service sockets separately. See [turn recovery](docs/recovery.md) and [restore boundaries](RESTORE.md).
