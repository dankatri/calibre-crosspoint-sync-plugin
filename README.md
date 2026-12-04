# CrossPoint Sync for Calibre

See how far you've read without opening each book on your reader. **CrossPoint Sync** imports reading progress from [CrossPoint Sync](https://sync.crosspointreader.com/) or a compatible KOSync server into custom columns in your [Calibre](https://calibre-ebook.com/) library.

[**Download the latest plugin ZIP**](https://github.com/dankatri/calibre-crosspoint-sync-plugin/releases/latest/download/calibre-crosspoint-sync.zip) | [Release history](https://github.com/dankatri/calibre-crosspoint-sync-plugin/releases)

The plugin can fill in percentage read, reading status, last read date, and device for books it matches. Sync runs on demand, in the background. It **only pulls progress into Calibre**: it does not transfer ebooks, change ebook files, or send edits in Calibre back to your reader.

## Requirements

- **Calibre 6 or later** on Windows, macOS, or Linux.
- An account on the hosted CrossPoint Sync service, a self-hosted CrossPoint Sync server, or a stock KOSync server.
- Books in your Calibre library and reading progress already uploaded by your reader to that same server.

## Install or update

1. Download [`calibre-crosspoint-sync.zip`](https://github.com/dankatri/calibre-crosspoint-sync-plugin/releases/latest/download/calibre-crosspoint-sync.zip). Keep it zipped; the automatically generated **Source code** ZIP is not the plugin.
2. In Calibre, open **Preferences > Plugins > Load plugin from file**, select the downloaded ZIP, and confirm the installation.
3. Restart Calibre. If **CrossPoint Sync** is not on the toolbar, open **Preferences > Toolbars & menus**, select the main toolbar, and add it.

To update, load the newer ZIP the same way and restart Calibre.

## Set up your first sync

1. In Calibre, open **Preferences > Add your own columns** and create at least one of the columns below. For a simple setup, start with **Progress percentage**. Apply the changes and restart if Calibre prompts you.
2. Open the **CrossPoint Sync** toolbar dropdown and choose **Configure CrossPoint Sync...**. You can also find it under **Preferences > Plugins > User interface action > CrossPoint Sync > Customize plugin**.
3. Enter the same **Server URL**, **Username**, and **Password** your reader uses. Leave the URL at `https://sync.crosspointreader.com` for the hosted service. For a self-hosted server, enter its base URL, not an API endpoint.
4. Click **Test Connection**. Under **Custom Column Mappings**, map any fields you want populated to the columns you created, then click **OK**.
5. Select a book you know you've synced from your reader and choose **Sync selected books**. Once it appears as **Updated** or **Unchanged** in the summary, you can run **Sync all books in library** from the toolbar.

### Custom columns

| What to show | Suggested lookup name | Calibre column type |
| --- | --- | --- |
| Progress percentage | `cp_percent` | Floating point numbers or Integers |
| Reading status | `cp_status` | Text, or text with a fixed set of permitted values |
| Last read date | `cp_last_read` | Date |
| Last device | `cp_device` | Text |
| Raw progress / XPath | `cp_progress` | Text |
| Synced document hash | `cp_doc_hash` | Text |

Enter the lookup names without a leading `#` when creating columns; Calibre adds it. For plain text, choose **Text, column shown in the Tag browser**, not comma-separated tags. For a progress column that shows `42%` rather than `42`, choose **Floating point numbers** and use `{0:.0%}` as its number format. For status, plain text works with any status sent by the server; if you use a fixed list, include the values you expect (commonly `Unread`, `Reading`, `Finished`, and `Abandoned`).

## How books are matched

CrossPoint Sync servers provide a list of progress records. The plugin tries the cached document hash first (if mapped), then the KOReader file hash, then the filename. As a fallback, it can compare title and author when the server provides that metadata. Mapping **Synced document hash** can make later syncs faster.

Stock KOSync servers do not provide a list, so the plugin looks up each book by its candidate hashes. Matching directly by filename or by title and author is unavailable in this mode, and a full-library sync may take longer. Start with **Sync selected books** if you have a large library.

The summary shows whether each book was updated, unchanged, unmatched, or had an error. Use **Dismiss Selected** or **Dismiss All Unmatched** to hide unmatched rows for the current library. Dismissed books still sync if a match becomes available. To show them again, use **Clear Dismissed Unmatched Books** in plugin settings.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Test Connection fails | Check the server base URL and account, confirm your computer can reach the server, and retry **Test Connection**. |
| A custom column isn't listed | Check that it exists in the current library and is a supported type. For text, use a single-value column. |
| A book is unmatched | Confirm its progress was uploaded to the same account. Renaming or converting the file can break hash matching. Try the same edition and format as on your reader, or enable title/author matching for a CrossPoint Sync server with that metadata. |
| Progress is shown as a number, not a percent | Set the format of a floating-point column to `{0:.0%}`, then sync again. |

The plugin stores the MD5-based authentication key required by CrossPoint Sync and KOSync, not your plaintext password. Treat the saved key like a password and use HTTPS for your server.

## Build from source

You don't need Python or developer tools to install the release ZIP. To build it yourself:

```bash
git clone https://github.com/dankatri/calibre-crosspoint-sync-plugin.git
cd calibre-crosspoint-sync-plugin
make build
```

Load `dist/calibre-crosspoint-sync.zip` in Calibre using the [installation steps](#install-or-update). On macOS, if Calibre is in `/Applications`, `make install` builds and loads the plugin from the command line.

Run `make test` with `pytest` available, and `make verify-calibre` to check that Calibre can load the package. If Calibre is installed elsewhere, pass the path to its debugger as `CALIBRE_DEBUG`.

## Feedback and license

For bugs and feature requests, [open a GitHub issue](https://github.com/dankatri/calibre-crosspoint-sync-plugin/issues/new). Include your plugin and Calibre versions, operating system, server type, and steps to reproduce. Leave out passwords, authentication keys, and private server details.

This project is released under the [MIT License](LICENSE).
