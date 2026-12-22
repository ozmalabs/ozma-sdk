# Delivery UI design review

## Findings and direction

The [Nextcloud navigation guide](https://docs.nextcloud.com/server/latest/user_manual/en/webinterface.html#navigating-the-interface) separates persistent app shortcuts and identity from app-specific actions. The [ownCloud web interface](https://doc.owncloud.com/webui/next/classic_ui/webinterface.html) also uses a shared app switcher. Adopt that separation. Take the document title and page canvas from Google Docs and the compact command grouping of the Microsoft 365 simplified ribbon. Keep Ozma's admitted plan as the sole source of destinations. A shortcut must never imply access to search, sharing, or sync services the host doesn't provide.

At fd4c7f2, `suite.js` rebuilds navigation per plan; the permanent 220px column, repeated kind/title and revision consume substantial editor space. `office.js` puts an OS picker, document selector, destructive commands, exports and formatting together. All five editors already share one versioned `{files: [{name, data}]}` value. Switching documents preserves edits in memory; Save commits the collection. Preserve those semantics, including explicit save and conflict feedback. Leave the separate admitted Files and Gallery resource views available.

## Design and SDK gaps

- Put identity, app title and navigation in compact shared chrome. Keep app names visible and the active app programmatically identifiable. Let long navigation scroll independently on phones.
- Enter directly into work. Use the document name as a switcher, keep creation, save state, Save and editing tools close at hand. Move imports, downloads and destructive actions into a keyboard-accessible disclosure. Give Writer a readable paper width and leave room for wide grids and drawing surfaces.
- The delivery SDK has DOM helpers local to each script and inconsistent button, focus, spacing and status styles. Share CSS tokens and small native controls across editors. A new framework or public widget ABI would add packaging and offline-cache work without improving the current five mount functions. Future SDK work: consolidate lifecycle cleanup, dirty state and selection history behind a common editor contract before exposing third-party widgets.
- Qualify with Chromium: switch apps and documents, save/reload, export, keyboard dismissal, narrow viewport and load/conflict handling. Preserve generation checks, the existing payload and the host's asset allowlist.
