# Excerpt: Markdown Web Clipper

Firefox add-on (desktop and Android) that turns the article you are reading, or just the
text you selected, into clean Markdown. Copy it, save it as a `.md` file or
send it to Obsidian as a new note, with optional front matter so clips arrive
as notes with properties. It can save a clip's pictures next to the note, and
copy a Markdown link to the page or to any link on it. Free, every feature
unlocked, no ads, no tracking, optional Ko-fi tip.

Why this one: MarkDownload has 11k daily users and a 4.9 star rating on AMO but
has not been updated since 2022-09, and it asks for access to every website at
install. The other big one, Obsidian Web Clipper (68k, active), is built around
one notes app and also asks for all sites. Excerpt asks for no site access at
all: it reads a page only when you click it there.

Separate from YouTube/Twitch Enhancer on purpose: YTE only runs on youtube.com
and twitch.tv and has no clipping or Markdown features, and a clipper has to
work on every site.

Also on Firefox for Android since 0.3.0, as the popup: see [Android](#android).

## Features

- **Article**: the readable part of the page (Mozilla Readability, the engine
  behind Firefox Reader View), without menus, sidebars, ads and footers.
- **Selection**: only what you selected. Cuts out of a code block, a list or a
  table keep their shape (a fenced block with its language, the original list
  numbers, a Markdown table). Dragging across table cells works too.
- **Whole page**: everything visible, nothing hidden.
- **Markdown**: headings, nested and task lists, links, images (as links to the
  picture on the web, or as files next to the note: see below), fenced code
  with the language when the page names it,
  tables (with colspan and rowspan), quotes, strikethrough, definition lists.
  Content inside web components (shadow DOM, open or closed) is included.
- **Copy or save**: the popup shows an editable preview with word and character
  counts. Save writes `<page title>.md`, with a name that is safe on Windows,
  macOS, Linux and in Obsidian links.
- **Send to Obsidian**: a new note in your vault, named after the page. Vault
  and folder are optional settings (empty: the vault Obsidian has open, and its
  own "Default location for new notes"), and the note can be made without
  opening it. See [Send to Obsidian](#send-to-obsidian).
- **Images next to the note**: off by default. With it on, Save also fetches
  the pictures the clip shows into a folder `<page title>.assets` beside the
  note, and the note points at those files instead of the web. Firefox asks
  for its "Download files" permission when the box is ticked. See
  [Images next to the note](#images-next-to-the-note).
- **Copy page link**: `[Page title](address)` for the page you are on, from the
  popup or with `Alt+Shift+L`, and "Copy link as Markdown" in the right-click
  menu of any link. Characters that mean something in Markdown are escaped.
  See [Links as Markdown](#links-as-markdown).
- **No popup needed**: right-click a page ("Clip page as Markdown") or a
  selection ("Clip selection as Markdown"), or press `Alt+Shift+M` (selection
  if there is one, else the article). Options say whether those copy, save or
  send to Obsidian. A small confirmation shows in the corner of the page for
  two seconds.
- **Front matter**: off by default. A template you can edit, with `{title}`,
  `{url}`, `{date}`, `{time}`, `{datetime}`, `{author}`, `{site}`,
  `{description}`, `{published}`. Inside a `---` block, values with quotes,
  colons or `#` are quoted or escaped so the YAML stays valid.
- **Options**: heading style (`#` or underlined), bullet (`-`, `*`, `+`), links
  inline or numbered references, keep images, start with the title as a heading.

## Send to Obsidian

Obsidian makes notes from `obsidian://new?...` addresses (its documentation:
help.obsidian.md/uri, "Create note"). Excerpt does what the official Obsidian
Web Clipper does (read in its source, `obsidian-note-creator.ts` and
`obsidian-url.ts`): it puts the clip on the clipboard, then sets the address
on the tab the clip came from with `tabs.update`, and Firefox hands it to the
app registered for `obsidian:`. The page stays where it is.

```
obsidian://new?name=<title>&clipboard&content=<what to do if the clipboard was empty>
obsidian://new?file=<folder>%2F<title>&vault=<vault>&silent=true&clipboard&content=...
```

- `clipboard` tells Obsidian to take the text from the clipboard, so a long
  article does not have to fit in an address. `content` is what Obsidian
  writes instead when it can not read the clipboard (its docs name Linux): a
  line that says to paste with Ctrl+V. Only when the clipboard itself can not
  be written does the text go into `content`.
- `name` when no folder is set (Obsidian then uses its "Default location for
  new notes"), `file` with the folder otherwise; the note name is the same as
  the `.md` file Save writes. `silent` when "Open the new note" is off.
- Folders are cleaned like file names: `/` or `\` between folders, no empty,
  `.` or `..` parts, none of `< > : " | ? * # ^ [ ]`, 200 characters at most.
- No new permission is needed.

Measured in Firefox 147 (2026-12-02):

- The first time, Firefox asks "Allow the extension Excerpt: Markdown Web
  Clipper to open the obsidian link with Obsidian?" with an "Always allow this
  extension to open obsidian links" box. Nothing reaches the app before that.
  After "Always allow" it does not ask again.
- With nothing registered for `obsidian:` (Obsidian not installed, or never
  started), Firefox does nothing at all: no message, no error. So Excerpt says
  it handed the clip to Obsidian, never that a note was made, and the popup
  says what to check if nothing opened.
- A 20,000-character address goes through Firefox to the app unchanged.
- A stand-in program for the test can not be used: Firefox's handler store
  keeps only a program's path, not its arguments. The E2E registers a web
  handler instead, in its throwaway profile, that hands the address to the test
  server (which answers `204 No Content`, so the page stays put as it does
  with the real app).

Not tried with the real Obsidian app: it is not installed on the build machine.
The address follows Obsidian's documentation and the official clipper.

## Images next to the note

Optional, and off until the box "Save a clip's images next to the note" is
ticked on the settings page. Ticking it makes Firefox ask for the one
permission this needs, `downloads` ("Download files and read and modify the
browser's download history"). Unticking it gives the permission back.

Why Firefox's download manager: Excerpt has no access to websites, so it can
not fetch a picture itself (a `fetch` from the add-on would need the site's
permission, and one from the page is stopped by the page's own rules as often
as not). The download manager can fetch any address, sends the cookies Firefox
has for that site like a normal download does, and writes straight to disk.

What Save does with the option on (popup, right-click menu and shortcut, when
those are set to save):

1. It finds the pictures the text still shows. An edited preview counts as it
   stands: a picture you deleted is not fetched. Pictures written out inside
   code blocks and code spans are text and stay as they are.
2. Each picture is downloaded once into `[folder/]<note>.assets/`, six at a
   time, at most 200 per note. The name comes from the last part of the
   picture's address, cleaned so every system takes it; a second `same.png`
   becomes `same-2.png`.
3. When all are in, or after 15 seconds, the note is written with the
   pictures' real names (`![alt](<note>.assets/dial.png)`). A picture that did
   not arrive keeps its web address, and the confirmation says how many came
   along ("Saved with 8 of 10 images: Title.md").
4. The pictures are taken out of Firefox's list of downloads again (the files
   stay), so the list shows one entry per note, not eleven.

Nothing is ever overwritten: Firefox numbers a name that is taken
(`Title(1).md`, `dial(1).png`), and the note is written last so that it can
name the files as they ended up. Notes saved this way always go to Firefox's
downloads folder, or to a folder inside it that the settings page names
("Clips/Web"); Firefox does not ask where to put them.

The address a picture is fetched from learns no more than it would from the
page itself. The `Referer` sent is the page's address for a picture of the same
site, only the site (`https://example.com/`) for a picture from elsewhere, and
nothing at all from an https page to an http picture or from a local file.
Some sites serve pictures only to their own pages; with this they still do.

Measured in Firefox 147 (2026-12-04):

- `downloads.download` never adds a file ending. It reports the type it was
  served or sniffed (`DownloadItem.mime`) while the download is still running,
  so a picture whose address has no ending (`/photo?size=large`) is fetched as
  `.jpg`, the likeliest guess, and fetched once more under the right ending
  only when the type says otherwise. A type that is no picture at all (a web
  page, JSON, a PDF) is thrown away: the note keeps the web address.
- It refuses any name its own clean-up would change, with "filename must not
  contain illegal characters": `" % * / : < > ? \ |`, control and invisible
  characters, a leading or trailing dot or space, and Windows device names
  (`con`, `nul`, `com1`, also with an ending). `safeName` in `background.js`
  cleans names to match; 40 odd names were tried against the real thing.
- Sub-folders in a name are created as needed. The final path is in
  `DownloadItem.filename`, numbered when the name was taken.
- A 404 ends as `interrupted` and leaves no file. `downloads.cancel` leaves no
  file either; `downloads.erase` drops the list entry and keeps the file.
- A `Referer` header is accepted and sent. Cookies go along as for any
  download. `Accept` is `*/*`.
- A blob URL made in the background page can be downloaded, which is how the
  note itself is written once the permission is there.
- The background page has `browser.downloads` the moment the permission is
  granted: no restart, no reload.

Limits: only Save does this, not Copy and not Send to Obsidian (a note made
through an `obsidian://` address can not bring files along). Pictures behind a
sign-in in a container tab may not arrive, because the download manager uses
the default cookie jar. `data:` pictures are left out of clips altogether, as
before. When every picture of a note fails, an empty `.assets` folder can be
left behind.

## Links as Markdown

"Copy page link" makes `[Title](address)`, with the title a clip of the page
would carry (the page's own headline where it has one, not the tab's title
with the site name tacked on). On a page Firefox keeps add-ons out of, the
tab's title and address are used, and since no confirmation can be shown in
such a page, the toolbar button shows a check mark for two seconds instead.
"Copy link as Markdown" on a link uses the link's text and address as Firefox
reports them for the right-click; it reads nothing from the page.

- In the text, `\`, `*`, `` ` ``, `[` and `]` are escaped, `_` only where it
  could start or end emphasis (`snake_case` stays as it is), and `<` only
  where it could open a tag. White space is collapsed.
- In the address, `(`, `)`, `<`, `>` and white space are percent-encoded, so
  an address with brackets can not end the link early.
- A link without text, or whose text is its address, becomes `<address>`.
- Links are not counted as clips (the "thank you" card counts clips).

## Privacy and permissions

- `activeTab`, `scripting`, `storage`, `menus`. No host permissions, so Firefox
  shows no permission prompt at install, and the add-on can not see any page
  until the user clicks its toolbar button, its menu entry or its shortcut there.
- Optional: `downloads`, asked for only when "Save a clip's images next to the
  note" is ticked, and given back when it is unticked.
- No `clipboardWrite`, and no `downloads` for saving a note alone: both turned
  out not to be needed (see below).
- All work happens on a detached copy of the page (`document.cloneNode(true)`),
  which loads nothing and runs nothing: the live page is never changed and no
  image or other request goes to the site (the E2E checks both).
- `data_collection_permissions: none`. Excerpt makes no network requests, with
  the one exception the user switches on: the picture downloads above, which
  go from Firefox straight to the sites the pictures are on.

## How it works

1. A click (popup, menu or shortcut) makes the background inject
   `vendor/Readability.js`, `vendor/turndown.js`, `content/markdown.js` and
   `content/clip.js` into the tab (`scripting.executeScript`).
2. `clip.js` copies the page, shadow trees included, and marks in the copy what
   is hidden on the real page (`checkVisibility()` on the real twin of each node).
3. Article mode runs Readability on the copy; selection mode maps the selected
   ranges onto the copy (`getComposedRanges` for ranges that cross a component).
4. `markdown.js` tidies the result (absolute links, lazy-loaded image addresses,
   line-number gutters and copy buttons next to code, heading anchor links) and
   converts it with Turndown plus its own rules for headings, lists, code,
   links, images, tables and quotes.

Things measured in Firefox 147 while building it:

- **Clipboard without `clipboardWrite`**: the background page may write to the
  clipboard for about 5 seconds after a menu click or a shortcut. A write
  started at once with `ClipboardItem({"text/plain": promise})` still lands when
  the text arrives later (tested with 7 s), so a long article never misses the
  window. A content script can not do the same after a shortcut (no user
  activation in the page). The popup's Copy button needs no permission either.
- **Saving without `downloads`**: a click on an `<a download>` with a blob URL
  saves the file from the popup, the background page or the content script.
  With "Always ask where to save files" on, the Save dialog gets the right name.
  A save started from the background page opens that dialog for the invisible
  background page (`chrome://extensions/content/dummy.xhtml`) instead of the
  browser window, so the menu and the shortcut save through the page, and only
  fall back to the background on pages served with
  `Content-Security-Policy: sandbox` (those can not start downloads). That
  fallback was only tried with a stand-in file picker, not a real dialog.
- `executeScript` on `about:addons` does not throw: it returns `[null]`. Both
  that and a thrown error are treated as "Firefox keeps add-ons out of here".
- A selection inside a frame from another site can not be read (activeTab is
  for the tab's own site); the menu entry then copies the plain selected text.
- In headless Firefox the popup panel does not take the keyboard focus by
  itself, so the E2E focuses it before pressing Enter. A real window does.
- Firefox shows 600px of a popup and scrolls the rest. With the link row the
  popup is 542px; with an error, the note after Send to Obsidian or the
  thank-you card, the one-line hint about the right-click menu steps aside,
  which keeps every state under 585px.

## Third-party code

Shipped unmodified in `src/vendor/`, with their license texts next to them.
Both are plain, unminified release files, so AMO needs no source upload.

| File | Library | Version | Source | License | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| `vendor/Readability.js` | Mozilla Readability | 0.6.0 | `package/Readability.js` from https://registry.npmjs.org/@mozilla/readability/-/readability-0.6.0.tgz (https://github.com/mozilla/readability) | Apache-2.0 | `34dcab3d0832d0019f02990eed6b6124e029e8c32b9f0c6f2550544ff8dff174` |
| `vendor/turndown.js` | Turndown | 7.2.5 | `package/dist/turndown.js` from https://registry.npmjs.org/turndown/-/turndown-7.2.5.tgz (https://github.com/mixmark-io/turndown) | MIT | `f46330e27d6009ecc3b001237e735cf58293772d2a465436a61de6f536b59a81` |

- `vendor/Readability.LICENSE.txt`: the package's `LICENSE.md` notice plus the
  full Apache License 2.0 text from https://www.apache.org/licenses/LICENSE-2.0.txt.
  The package has no NOTICE file.
- `vendor/turndown.LICENSE.txt`: the package's `LICENSE` (MIT, Dom Christie).
  `turndown.js` also keeps the MIT notice of collapse-whitespace (Luc Thevenard)
  that it contains.
- Both licenses allow shipping inside an MPL-2.0 add-on: MPL-2.0 is file-level
  copyleft and lets a "Larger Work" include files under other licenses
  (section 3.3). The two library files stay under their own licenses; only our
  own files are MPL-2.0. Apache-2.0 and MIT only ask that the license and
  copyright notices travel with the files, which they do.
- Turndown 7.2.5 was a week old when vendored (2026-11-04). Its `dist/turndown.js`
  was diffed against 7.2.4: the only change is a faster way of joining output
  (an array instead of string concatenation). Neither file makes network
  requests or uses `eval`.

**Lint**: `web-ext lint` reports 0 errors, 0 notices and 2 warnings, both
`UNSAFE_VAR_ASSIGNMENT` inside `vendor/Readability.js` (lines 1549 and 1928:
Readability resets its own working copy with `innerHTML`). The linter's list of
known libraries contains neither Readability nor Turndown, so it scans them like
our own code. The warnings can only go away by editing the library, which AMO
reviewers would then have to check by hand against the original. Here
Readability only ever runs on a detached copy of the page that has no browsing
context, so nothing it parses can run or load.

## Android

Listed for Firefox for Android since 0.3.0 (`gecko_android` in the manifest).
There Excerpt is its popup:

- The popup opens from Firefox's menu, Extensions, Excerpt, and fills the
  screen (`html.android` in `popup.css`; on a computer the panel stays 460 px).
  A selection made before opening the menu is still there, and the popup
  switches to Selection as it does on a computer. A finger gets no tooltip, so
  a line under the modes says how to clip part of the page.
- `menus` and `commands` do not exist on Firefox for Android, so there are no
  right-click entries and no shortcuts, and the settings page hides their card.
- Copy works. Save clicks a blob link as on a computer; Firefox for Android
  asks "Download file?" over the popup, so the popup says "Firefox asks to
  download ..." instead of "Saved".
- No pictures next to the note: `downloads.download` from an add-on never gets
  an answer there, so `mayDownload` says no on Android, Save writes the note
  alone, and the settings page hides that card.
- Send to Obsidian needs the Obsidian app on the device; the popup and the
  settings page say so on Android.

Tested by hand on the Android emulator (Android 16, x86_64) with Firefox for
Android 162.0, with a debug copy under its own gecko id, driven over adb and
Firefox's remote debugging protocol: the popup and the settings page at 360 dp
without sideways scrolling, Copy (pasted back and compared), Save (the file in
Downloads is the same as `tests/expected/article.md`), a long-press selection
clipped as Selection, and Send to Obsidian without the app (the note shows,
nothing opens, the page stays as it was). Send to Obsidian with the Obsidian
app installed was not tested: the emulator has no Play Store.

## Layout

```
src/                       everything that ships
  manifest.json
  background.js            injects the clipper, right-click menu, shortcuts, copy/save without the popup,
                           page links, saving a note with its pictures (optional downloads permission)
  content/clip.js          reads the page: copy with shadow trees, selection, article, page
  content/markdown.js      tidy + Turndown rules, front matter template, file names
  popup/                   mode switch, editable preview, Copy, Save, front matter toggle
  options/                 Markdown style, front matter template, menu/shortcut action, support
  shared/settings.js       settings defaults and validation (classic script, used everywhere)
  shared/link.js           Markdown links: escaping of text, addresses and file paths
  shared/support.*         Ko-fi pill + one-time milestone card: a rating ask first, tips later (from the template)
  shared/more-addons.*     "More free add-ons" card + rate link (same file in every add-on; set `live: true` as listings are approved)
  vendor/                  Readability, Turndown and their licenses (unmodified)
store-assets/listing.json  AMO listing text, categories, Ko-fi contributions_url, captions
store-assets/screenshots/  1280x800 listing images (made by tests/screenshots.py)
tests/                     real-Firefox E2E, test pages, expected Markdown, screenshot generator
tools/release.py           build / lint / submit / status / contrib / screenshots
```

Storage keys (`browser.storage.local`): `settings` (`headingStyle`, `bullet`,
`linkStyle`, `images`, `titleHeading`, `frontMatter`, `frontMatterTemplate`,
`quickAction` (`copy`, `save` or `obsidian`), `obsidianVault`,
`obsidianFolder`, `obsidianOpen`, `saveImages`, `saveFolder`), `stats` (`clips`, for the milestone card
after 25 and 250 clips), `supportNudge`. Settings are saved one change after
another (`ExcerptSettings.save` queues them), so ticking a box right after
typing a folder can not lose the folder.

## Develop and test

```powershell
python tools/release.py lint                 # build + web-ext lint the zip (0 errors, 2 library warnings, 0 notices)
python -m pip install selenium pillow        # once, ideally in a venv, for the tests
python tests/e2e_firefox.py                  # 307 checks in headless Firefox, about 2.5 min
python tests/e2e_firefox.py main             # one session only: main ask idle obsidian link images android
python tests/screenshots.py                  # regenerate store screenshots
```

The E2E installs the extracted built zip, serves `tests/pages/` on
127.0.0.1:8961 and compares the Markdown with `tests/expected/*.md` (and
strings in the test) character for character. Because the add-on only has
`activeTab`, the test goes through Firefox's own UI (geckodriver
`--allow-system-access`): the real toolbar button and popup panel, the real
right-click menu, the real shortcut. Nothing is granted by hand. The clipboard
is read back from Firefox itself (headless Firefox has its own, yours is not
touched) and saved files land in a temp folder.

What it covers: article, whole page and selection output for a page with
headings, nested lists, links, code blocks with and without a language, a
table, a quote, images (lazy-loaded, linked, data: and tracking pixels); eleven
kinds of selection; an edge-case page (escaping, task lists, broken nesting,
tables with spans, captions, layout and nested tables, code gutters and copy
buttons, embeds, hidden content); the options and front matter (YAML quoting of
a title with quotes, colon and `#`); file names; frames from the same and
another site; web components with open, closed and nested shadow trees; a 6000
paragraph article through the shortcut; a strict CSP page; a sandboxed page; an
empty page, a page of links, an SVG file and `about:addons`; the milestone
card; Firefox's "always ask where to save"; every action with the
background page asleep first (as it usually is in real use); Send to
Obsidian from the popup, the menu and the shortcut (Firefox's first-time
question and "Always allow", the exact address with and without vault, folder
and "open the note", the clipboard, the edited text, the settings card, folder
clean-up); page links from the popup, the shortcut and the right-click menu
(five kinds of link, a title full of Markdown characters, links inside frames
from the same and another site, `about:addons`, the popup's height in every
state); and saving with pictures: Firefox's real permission question refused
and then allowed, ten pictures of which two never arrive (one gone, one a web
page), one without a file ending, two of the same name, one from another site
and one that is served only with the right `Referer`, every saved file compared
byte for byte, a second save that must not overwrite the first, an edited
preview, a folder setting, the menu and the shortcut, a picture that stalls
(the note is written after 15 seconds without it), and the permission taken
back in Firefox's own settings. The real toolbar panel stays 460 px wide.

The `android` session opens the popup and the settings page in a frame at
phone size whose `runtime.getPlatformInfo` answers "android" (the stand-in is
in place before the page's own scripts ask), without the right-click menu and
the shortcut: no card for those and no saved-files card on the settings page,
the Obsidian card's line about the app, the hint for selecting on a touch
screen, Save with "Firefox asks to download" and never through `downloads`
(also from the background, with the permission granted), Send to Obsidian
with the phone's fallback line and the note about the app, nothing sticking
out sideways at 412 and 360 px, and the desktop popup unchanged. The rest of
Android was checked by hand on the emulator: see [Android](#android).

Result on Firefox 147 (2026-12-15, version 0.3.0): 307 of 307.

Manual: `about:debugging#/runtime/this-firefox` → Load Temporary Add-on → `src/manifest.json`.

## Known limits

- Images are links to the picture on the web unless "Save a clip's images next
  to the note" is on, and then only for Save: see
  [Images next to the note](#images-next-to-the-note) for what that can not do.
- Article mode, like Reader View, ignores the page's style sheets: text the page
  hides with CSS (a closed FAQ answer, a collapsed section, a `<details>` that is
  shut) can show up in an Article clip. Whole page mode leaves out everything
  the reader can not see.
- A selection inside a frame from another site comes as plain text.
- Firefox's own pages (about:, addons.mozilla.org, the PDF viewer, Reader View)
  can not be clipped: Firefox lets no add-on in there.

## Release

Submitted to AMO on 2026-11-11: add-on id 3125202, slug
`excerpt-markdown-web-clipper`, version 0.1.0, waiting for review. gecko id
`excerpt-markdown-clipper@c4rcer`, license MPL-2.0, categories "Feeds, News &
Blogging" and "Web Development", Firefox desktop only. AMO's own validation:
0 errors, 2 warnings (the Readability lines above), 0 notices.

Read back from the API after the submit: the description has its 6 bold
headings and no literal tags, the Ko-fi Contribute link is set, and the 3
screenshots are on the listing at 1280x800 with their captions. The listing
create waited about 5.8 hours on AMO's daily write limit, and the screenshot
upload about 3 more hours.

0.1.3 (Send to Obsidian) was submitted on 2026-12-02 with a new summary and
description and new screenshots 1 and 2. AMO's own validation: 0 errors, the
same 2 Readability warnings, 0 notices.

0.2.0 (Copy page link, images next to the note) was submitted on 2026-12-13
with the new listing text in ten languages. It added one optional permission
(`downloads`) and one shortcut (`Alt+Shift+L`).

0.3.0 (Firefox for Android) is built and tested but not submitted yet. It adds
no permission; the listing's compatibility, its Android line and its
permission paragraph change with it.

```powershell
python tools/release.py status                              # review state
python -u tools/release.py submit --notes "What changed"    # later versions
```

Bump `version` in `src/manifest.json` for every later submit. AMO reads the
listing description as Markdown, so `store-assets/listing.json` uses
`**Heading**`. `release.py` only sends the description when it creates the
listing; a later text change needs a PATCH of `description` on
`/addons/addon/<gecko id>/`.
