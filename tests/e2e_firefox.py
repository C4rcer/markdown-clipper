"""End-to-end test of Excerpt in a real Firefox (Selenium + geckodriver).

  python -m pip install selenium pillow      (once, ideally in a venv)
  python tools/release.py build
  python tests/e2e_firefox.py [main] [ask] [idle] [obsidian] [link] [images] [android]

Loads the built zip as a temporary add-on in throwaway profiles, serves
tests/pages on 127.0.0.1:8961 and compares the Markdown that comes out with the
files in tests/expected, character for character. Every browser runs headless
and muted.

Excerpt only has activeTab, so nothing works until Firefox sees a real user
action. The test makes those through the browser's own UI (geckodriver
--allow-system-access): it clicks the toolbar button, picks the entries in the
right-click menu and presses the keyboard shortcut. Nothing is granted by hand.
The clipboard is Firefox's own headless one; yours is not touched. Saved files
go to a temp folder.

Sessions (all run when none is named):
  main   popup, modes, selections, menu, shortcut, options, front matter, frames,
         strict CSP and sandboxed pages, pages add-ons can not enter
  ask    Firefox set to "always ask where to save files" (the file picker is
         replaced by a stand-in that answers at once)
  idle   the background page asleep before every action, as it usually is
  obsidian  Send to Obsidian, with a stand-in registered for obsidian:// links in the
         throwaway profile (Obsidian is not installed on the test machine)
  link   Copy page link (popup, Alt+Shift+L) and "Copy link as Markdown" on links
  images Save a clip's images next to the note: Firefox's permission question is
         answered for real; the pictures come from the test server (tests/harness.py)
  android  the popup and the settings page the way Firefox for Android runs them, as far
         as desktop Firefox can show it: each in a frame at phone size whose
         getPlatformInfo answers "android", without the right-click menu and the
         shortcuts, from before the page's own scripts start
"""
import datetime
import json
import os
import re
import shutil
import sys
import time
from urllib.parse import parse_qs, quote, urlparse

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from harness import (ADDON_ID, EXT, PICTURES, ROOT, Fx, Server, big_markdown, png, unpack_build, wait)

PORT = 8961
BASE = f"http://127.0.0.1:{PORT}"
OTHER_HOST = "excerpt-frame.test"  # mapped to 127.0.0.1: a second site for the cross-origin frame
KOFI = "https://ko-fi.com/carcer7378"
TITLE = "How Tidal Clocks Work"
FILE = TITLE + ".md"
MENU_PAGE = "Clip page as Markdown"
MENU_SELECTION = "Clip selection as Markdown"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    shown = str(detail).replace(chr(10), " / ")[:300]
    line = ("PASS " if ok else "FAIL ") + name + (f"  [{shown}]" if detail != "" else "")
    print(line.encode("ascii", "replace").decode(), flush=True)  # Windows consoles choke on a check mark


def expected(name):
    return (ROOT / "tests" / "expected" / name).read_text(encoding="utf-8").replace("{BASE}", BASE) \
        .replace("{OTHER}", f"http://{OTHER_HOST}:{PORT}")


def same(name, got, want):
    """Exact comparison; on a mismatch, show the first place where the two differ."""
    if got == want:
        check(name, True)
        return
    if not isinstance(got, str):
        check(name, False, f"got {got!r}")
        return
    at = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
    check(name, False, f"differs at {at}: got {got[max(0, at - 30):at + 40]!r} want {want[max(0, at - 30):at + 40]!r}")


def clear_downloads(fx):
    for p in fx.downloads.iterdir():
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()


def grant(fx):
    """Open and close the real popup: the user action that gives the add-on this tab."""
    fx.click_toolbar_button()
    wait(fx.panel_url, 5)
    time.sleep(0.5)
    fx.close_panel()


# Selections on article.html, built the way a mouse drag would leave them, and the Markdown each must give.
SELECTIONS = [
    ("words with bold and italic inside one paragraph", """
        const p = document.getElementById('intro'); const r = document.createRange();
        r.setStart(p.querySelector('strong').firstChild, 0); r.setEnd(p.querySelector('em').firstChild, 4); sel.addRange(r);""",
     "**one pointer**, and that pointer ignores the sun completely: it follows the *moon*\n"),
    ("a heading, a paragraph and the first list item", """
        const r = document.createRange(); r.setStartBefore(document.getElementById('reading'));
        r.setEndAfter(document.querySelector('#post > ul > li')); sel.addRange(r);""",
     "## Reading the dial\n\nThe dial is split in two halves. On the way down the left side the water is falling, "
     "on the way up the right side it is rising:\n\n- Pointer at the top: **high tide**.\n"),
    ("items 2 and 3 of a numbered list keep their numbers", """
        const ol = document.querySelector('#post > ol'); const r = document.createRange();
        r.setStartBefore(ol.children[1]); r.setEndAfter(ol.children[2]); sel.addRange(r);""",
     "2. Wait for that moment, ideally near a full or new moon.\n   1. Put in a fresh battery.\n"
     "   2. Turn the pointer to \"High Tide\".\n3. Check it again after a month.\n"),
    ("part of a code block stays a code block, with its language", """
        const t = document.querySelector('code.language-js').firstChild; const r = document.createRange();
        r.setStart(t, t.data.indexOf('function')); r.setEnd(t, t.data.length); sel.addRange(r);""",
     "```js\nfunction pointerAngle(now, lastHighTide) {\n  const phase = ((now - lastHighTide) % TIDE_MS) / TIDE_MS;\n"
     "  return phase * 360; // 0 = high tide, 180 = low tide\n}\n```\n"),
    ("code whose language is named on a wrapper around it", """
        const t = document.querySelector('.highlight-source-python pre').firstChild; const r = document.createRange();
        r.setStart(t, 0); r.setEnd(t, t.data.indexOf('def') - 2); sel.addRange(r);""",
     "```python\nTIDE_S = 44714\n```\n"),
    ("a few characters of inline code stay code", """
        const t = document.querySelector('#post p code').firstChild; const r = document.createRange();
        r.setStart(t, 0); r.setEnd(t, 3); sel.addRange(r);""",
     "`447`\n"),
    ("two table rows become a table", """
        const b = document.querySelector('#drift-table tbody'); const r = document.createRange();
        r.setStartBefore(b.rows[1]); r.setEndAfter(b.rows[2]); sel.addRange(r);""",
     "|  |  |  |\n| --- | --- | --- |\n| First quarter | Neap | up to 60 min |\n| Last quarter | Neap | up to 60 min |\n"),
    ("table cells picked one by one (how Firefox selects when dragging across cells)", """
        const b = document.querySelector('#drift-table tbody');
        for (const [row, cell] of [[0, 0], [0, 1], [1, 0], [1, 1]]) {
          const r = document.createRange(); r.selectNode(b.rows[row].cells[cell]); sel.addRange(r);
        }""",
     "|  |  |\n| --- | --- |\n| New or full | Spring |\n| First quarter | Neap |\n"),
    ("the whole table, heading row included", """
        const r = document.createRange(); r.selectNode(document.getElementById('drift-table')); sel.addRange(r);""",
     "| Moon phase | Tide type | Typical error |\n| --- | --- | --- |\n| New or full | Spring | under 10 min |\n"
     "| First quarter | Neap | up to 60 min |\n| Last quarter | Neap | up to 60 min |\n"),
    ("words out of a quote stay plain words", """
        const t = document.querySelector('#quote p').firstChild; const r = document.createRange();
        r.setStart(t, t.data.indexOf('forgive')); r.setEnd(t, t.data.indexOf('forgive') + 10); sel.addRange(r);""",
     "forgive it\n"),
    ("a picture inside a link, with the words around it", """
        const p = document.querySelector('#post a[href$=".pdf"]').parentNode; const r = document.createRange();
        r.setStart(p.childNodes[2], p.childNodes[2].data.indexOf('use a table')); r.setEndAfter(p.querySelector('a')); sel.addRange(r);""",
     f"use a table. A [![Tide table for 2026]({BASE}/img/table-thumb.png)]({BASE}/downloads/tide-table-2026.pdf)\n"),
]

TRICKY_TEMPLATE = """---
title: {title}
quoted: "{title}"
single: '{title}'
source: {url}
author: {author}
site: {site}
published: {published}
description: {description}
tags: [clip, {site}]
unknown: {nope}
---
Clipped {date} at {time} ({datetime}) from {title}"""

TRICKY_HEAD = f"""---
title: "Tom's \\"Tide\\": notes #1"
quoted: "Tom's \\"Tide\\": notes #1"
single: 'Tom''s "Tide": notes #1'
source: {BASE}/tricky.html
author: A. B. O'Neil
site: 127.0.0.1
published:
description: "Notes: a \\"quoted\\" summary"
tags: [clip, 127.0.0.1]
unknown: {{nope}}
---
"""


def today():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def session_main(unpacked, srv):
    fx = Fx(unpacked, hosts=[OTHER_HOST])
    d = fx.d
    article = expected("article.md")
    try:
        # ------------------------------------------------ the toolbar button, clicked for real
        fx.open(srv.url("article.html"))
        check("no access to the page before the user acts", fx.has_active_tab() is False)
        where = fx.click_toolbar_button()
        check("toolbar button sits in the navigation bar", where == "nav-bar", where)
        url = wait(fx.panel_url, 5)
        check("clicking it opens the popup", isinstance(url, str) and url.endswith("/popup/popup.html"), url)
        check("and gives activeTab for this tab", fx.has_active_tab() is True)
        wait(lambda: fx.panel_eval("content.document.getElementById('copy').disabled") is False, 6)
        same("real popup: preview is the article as Markdown",
             fx.panel_eval("content.document.getElementById('preview').value"), article)
        # In the real panel the viewport is as wide as the popup's body, so a phone rule such as
        # @media (max-width: 500px) would widen the panel. Only this check, on the first real open, sees that.
        widths = []

        def still():
            widths.append(fx.chrome("""
              const b = document.querySelector("browser.webextension-popup-browser");
              return b ? Math.round(b.getBoundingClientRect().width) : null;"""))
            return len(widths) >= 3 and widths[-1] is not None and widths[-1] == widths[-2] == widths[-3]

        wait(still, 6, 0.25)
        check("real popup: the panel stays 460 px wide, no phone rule widens it", widths[-1:] == [460], widths[-4:])
        check("real popup: Copy has the focus, so Enter copies",
              fx.panel_eval("content.document.activeElement && content.document.activeElement.id") == "copy")
        fx.clear_clipboard()
        fx.focus_panel()
        fx.press(Keys.ENTER)
        same("real popup: Enter copies the Markdown", fx.copied(), article)
        check("real popup: says Copied", wait(lambda: "Copied" in (fx.panel_eval("content.document.getElementById('copy').textContent") or ""), 3))
        fx.chrome("""
          const b = document.querySelector("browser.webextension-popup-browser");
          b.messageManager.loadFrameScript("data:," + encodeURIComponent("content.document.getElementById('save').click();"), false);
        """)
        same("real popup: Save writes a .md file named after the article", fx.saved(FILE), article)
        check("real popup: no other file appeared", fx.saved_names() == [FILE], fx.saved_names())
        fx.close_panel()
        clear_downloads(fx)

        perms = fx.api("return (await browser.permissions.getAll());")
        check("no host permissions at all", perms.get("origins") == [], perms)
        check("permissions are activeTab, menus, scripting, storage",
              sorted(perms.get("permissions", [])) == ["activeTab", "menus", "scripting", "storage"], perms.get("permissions"))
        check("two clips counted so far (copy and save)", wait(lambda: fx.clips() == 2, 3), fx.clips())

        # ------------------------------------------------ popup (as a tab in the second window, pointed at the page)
        before_html = fx.js("return document.documentElement.outerHTML")
        before_requests = len(srv.requests)
        fx.popup()
        same("popup: article mode by default", fx.preview(), article)
        check("popup: Article is the checked mode",
              d.find_element(By.CSS_SELECTOR, '#mode button[data-mode="article"]').get_attribute("aria-checked") == "true")
        check("popup: Selection is switched off while nothing is selected",
              not d.find_element(By.CSS_SELECTOR, '#mode button[data-mode="selection"]').is_enabled())
        check("popup: on desktop the button's tooltip says why, with no extra line (that is for Android)",
              not d.find_element(By.ID, "selectionHint").is_displayed()
              and d.find_element(By.CSS_SELECTOR, '#mode button[data-mode="selection"]').get_attribute("title") == "Select some text on the page first")
        check("popup: shows word and character counts", d.find_element(By.ID, "count").text == f"520 words \u00b7 {len(article):,} characters",
              d.find_element(By.ID, "count").text.encode("ascii", "replace").decode())
        check("popup: shows the file name", d.find_element(By.ID, "file").text == FILE, d.find_element(By.ID, "file").text)
        check("popup: shows the shortcut", wait(lambda: d.find_element(By.ID, "shortcut").text == "Alt+Shift+M", 3),
              d.find_element(By.ID, "shortcut").text)
        check("popup: has the Ko-fi pill",
              d.find_element(By.CSS_SELECTOR, "header a[data-support]").get_attribute("href") == KOFI)
        check("popup: no thank-you card for a new user", not d.find_element(By.ID, "supportCard").is_displayed())
        check("popup: no note about a missing article", not d.find_element(By.ID, "note").is_displayed())

        fx.clear_clipboard()
        fx.to_ext()
        d.find_element(By.ID, "copy").click()
        same("popup: Copy puts the Markdown on the clipboard", fx.copied(), article)
        fx.to_ext()
        check("popup: button and toast confirm the copy",
              "Copied" in d.find_element(By.ID, "copy").text and "Copied as Markdown" in d.find_element(By.ID, "toast").text)
        d.find_element(By.ID, "save").click()
        same("popup: Save writes the file", fx.saved(FILE), article)
        fx.to_ext()
        check("popup: toast names the saved file", FILE in d.find_element(By.ID, "toast").text, d.find_element(By.ID, "toast").text)
        clear_downloads(fx)

        same("popup: Whole page mode has the menus, sidebar and footer too", fx.popup_mode("page"), expected("article-page.md"))
        same("popup: back to Article", fx.popup_mode("article"), article)

        d.find_element(By.ID, "preview").send_keys(Keys.CONTROL, Keys.END)
        d.find_element(By.ID, "preview").send_keys("My own note.")
        check("popup: the preview can be edited, the count follows",
              d.find_element(By.ID, "count").text.startswith("523 words"), d.find_element(By.ID, "count").text[:12])
        fx.clear_clipboard()
        fx.to_ext()
        d.find_element(By.ID, "copy").click()
        same("popup: Copy takes the edited text", fx.copied(), article + "My own note.")
        fx.to_ext()
        d.find_element(By.ID, "save").click()
        same("popup: Save takes the edited text", fx.saved(FILE), article + "My own note.")
        clear_downloads(fx)

        check("clipping left the page exactly as it was", fx.js("return document.documentElement.outerHTML") == before_html)
        check("clipping loaded nothing from the site (not even the lazy image)",
              len(srv.requests) == before_requests and not any("lazy-moonrise" in r for r in srv.requests),
              srv.requests[before_requests:])

        # ------------------------------------------------ selections
        for name, script, want in SELECTIONS:
            fx.select(script)
            fx.popup()
            same("selection: " + name, fx.preview(), want)
        fx.to_ext()
        sel_btn = d.find_element(By.CSS_SELECTOR, '#mode button[data-mode="selection"]')
        check("popup: with text selected it opens in Selection mode",
              sel_btn.is_enabled() and sel_btn.get_attribute("aria-checked") == "true")
        same("popup: Article is still one click away", fx.popup_mode("article"), article)
        same("popup: and back to Selection", fx.popup_mode("selection"), SELECTIONS[-1][2])
        fx.select("")
        fx.popup()
        same("popup: selection gone, article again", fx.preview(), article)

        # ------------------------------------------------ right-click menu, for real
        fx.clear_clipboard()
        labels = fx.menu_labels("#intro")
        check("menu: on the page there is one entry, Clip page", labels == [MENU_PAGE], labels)
        clips = fx.clips()
        check("menu: Clip page can be chosen", fx.menu_click("#intro", MENU_PAGE) is True)
        same("menu: Clip page copies the article", fx.copied(), article)
        check("menu: the page confirms it", wait(lambda: fx.toast() == "\u2713 Copied 520 words as Markdown", 4),
              (fx.toast() or "").encode("ascii", "replace").decode())
        check("menu: the clip is counted", wait(lambda: fx.clips() == clips + 1, 3))
        check("menu: the confirmation goes away by itself", wait(lambda: fx.toast() is None, 5))
        check("menu: and the page is as it was", fx.js("return document.documentElement.outerHTML") == before_html)

        fx.select(SELECTIONS[0][1])
        labels = fx.menu_labels("#intro strong")
        check("menu: on selected text there is one entry, Clip selection", labels == [MENU_SELECTION], labels)
        fx.clear_clipboard()
        fx.menu_click("#intro strong", MENU_SELECTION)
        same("menu: Clip selection copies the selection", fx.copied(), SELECTIONS[0][2])
        check("menu: with the word count", wait(lambda: fx.toast() == "\u2713 Copied 13 words as Markdown", 4),
              (fx.toast() or "").encode("ascii", "replace").decode())

        # ------------------------------------------------ keyboard shortcut, pressed for real
        fx.clear_clipboard()
        fx.shortcut()
        same("shortcut: with text selected it clips the selection", fx.copied(), SELECTIONS[0][2])
        fx.select("")
        fx.clear_clipboard()
        fx.shortcut()
        same("shortcut: without a selection it clips the article", fx.copied(), article)

        # ------------------------------------------------ menu and shortcut set to save a file
        fx.settings(quickAction="save")
        wait(lambda: fx.toast() is None, 5)
        fx.clear_clipboard()
        fx.menu_click("#intro", MENU_PAGE)
        same("save: Clip page writes the file", fx.saved(FILE), article)
        check("save: the page names the file", wait(lambda: fx.toast() == "\u2713 Saved " + FILE, 4),
              (fx.toast() or "").encode("ascii", "replace").decode())
        check("save: the clipboard is left alone", fx.clipboard() is None, fx.clipboard())
        clear_downloads(fx)
        fx.select(SELECTIONS[3][1])
        fx.shortcut()
        same("save: the shortcut saves the selection", fx.saved(FILE), SELECTIONS[3][2])
        clear_downloads(fx)
        fx.select("")
        fx.settings(quickAction="copy")

        # ------------------------------------------------ the edge-case page
        fx.open(srv.url("extras.html"))
        grant(fx)
        fx.popup()
        same("edge cases: article mode", fx.preview(), expected("extras-article.md"))
        same("edge cases: whole page mode leaves out what is hidden", fx.popup_mode("page"), expected("extras-page.md"))
        fx.js("const a = document.getElementById('area'); a.focus(); a.setSelectionRange(0, 4);")
        labels = fx.menu_labels("#area")
        check("menu: text selected in a text box offers Clip selection", labels == [MENU_SELECTION], labels)
        fx.clear_clipboard()
        fx.menu_click("#area", MENU_SELECTION)
        same("menu: text from a text box is copied as it is", fx.copied(), "area\n")

        # ------------------------------------------------ web components (shadow trees)
        fx.open(srv.url("shadow.html"))
        grant(fx)
        fx.popup()
        same("components: article mode includes what their shadow trees show", fx.preview(), expected("shadow.md"))
        same("components: whole page mode too", fx.popup_mode("page"), expected("shadow.md"))
        fx.select("""
          const lead = document.getElementById('lead').firstChild; const em = document.querySelector('#note em').firstChild;
          sel.setBaseAndExtent(lead, lead.data.indexOf('a clip has'), em, 3);""")
        fx.popup()
        same("components: a selection that runs across two of them", fx.preview(),
             "a clip has to contain what a reader sees in each.\n\n```js\nconst high = 12.42;\nconst low = high / 2;\n```\n\n"
             "A note whose label comes from the component and whose text comes from the page:\n\n**Note:** Slotted *lig*\n")
        fx.select("")
        spot = fx.js("const r = document.getElementById('code').shadowRoot.querySelector('code').getBoundingClientRect(); return [r.left + 30, r.top + 8];")
        fx.to_page()
        ac = ActionChains(d)
        ac.w3c_actions.pointer_action.move_to_location(int(spot[0]), int(spot[1]))
        ac.double_click().perform()
        check("components: a double-click selects a word inside a shadow tree", fx.js("return getSelection().toString().trim()") == "const",
              fx.js("return getSelection().toString()"))
        fx.popup()
        same("components: that selection is clipped as code, with the language of the component", fx.preview(), "```js\nconst\n```\n")
        fx.select("")

        # ------------------------------------------------ options page
        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "shortcut").text == "Alt+Shift+M", 4)
        check("options: shows the shortcut", d.find_element(By.ID, "shortcut").text == "Alt+Shift+M")
        check("options: has the Ko-fi link", d.find_element(By.CSS_SELECTOR, "a[data-support]").get_attribute("href") == KOFI)
        check("options: on desktop the cards for the menu and shortcut and for saved files are there",
              d.find_element(By.ID, "quickCard").is_displayed() and d.find_element(By.ID, "filesCard").is_displayed())
        check_more_addons(fx.api)
        check_milestone_card(fx.api)
        checked = {n: d.find_element(By.CSS_SELECTOR, f'input[name="{n}"]:checked').get_attribute("value")
                   for n in ("headingStyle", "bullet", "linkStyle", "quickAction")}
        check("options: start at the defaults",
              checked == {"headingStyle": "atx", "bullet": "-", "linkStyle": "inline", "quickAction": "copy"}
              and d.find_element(By.ID, "images").is_selected() and d.find_element(By.ID, "titleHeading").is_selected()
              and not d.find_element(By.ID, "frontMatter").is_selected(), checked)
        check("options: lists the nine placeholders",
              [e.text for e in d.find_elements(By.CSS_SELECTOR, "#placeholders dt")]
              == ["{title}", "{url}", "{date}", "{time}", "{datetime}", "{author}", "{site}", "{description}", "{published}"])
        for css in ('input[name="headingStyle"][value="setext"]', 'input[name="bullet"][value="*"]',
                    'input[name="linkStyle"][value="reference"]', "#images", "#titleHeading"):
            d.find_element(By.CSS_SELECTOR, css).click()
        got = wait(lambda: (lambda s: s if s.get("titleHeading") is False else None)(fx.store().get("settings") or {}), 4)
        check("options: every change is saved at once",
              isinstance(got, dict) and got.get("headingStyle") == "setext" and got.get("bullet") == "*"
              and got.get("linkStyle") == "reference" and got.get("images") is False, got)

        fx.open(srv.url("article.html"))
        grant(fx)
        fx.popup()
        same("options: underlined headings, * bullets, numbered links, no images, no title", fx.preview(), expected("article-options.md"))
        fx.settings(headingStyle="atx", bullet="+", linkStyle="inline", images=True, titleHeading=True)
        fx.popup()
        same("options: + bullets", fx.preview(), article.replace("\n- ", "\n+ ").replace("\n  - ", "\n  + "))
        fx.settings(bullet="-")

        # ------------------------------------------------ front matter
        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "template").get_attribute("value") != "", 4)
        default_template = d.find_element(By.ID, "template").get_attribute("value")
        check("front matter: the default template has title, source and date",
              default_template == '---\ntitle: "{title}"\nsource: {url}\nclipped: {date}\n---', default_template)
        check("front matter: Reset is off while the template is the default", not d.find_element(By.ID, "templateReset").is_enabled())
        d.find_element(By.ID, "frontMatter").click()
        wait(lambda: (fx.store().get("settings") or {}).get("frontMatter") is True, 4)
        day = today()
        fx.popup()
        head = f'---\ntitle: "{TITLE}"\nsource: {BASE}/article.html\nclipped: {{}}\n---\n\n'
        got = fx.preview()
        check("front matter: default block on top of the article", got in (head.format(day) + article, head.format(today()) + article),
              got[:120])
        check("front matter: the popup box is ticked", d.find_element(By.ID, "frontMatter").is_selected())
        fx.select(next(s for s in SELECTIONS if s[0].startswith("words out of a quote"))[1])
        fx.popup()
        got = fx.preview()
        check("front matter: on a selection too", got in (head.format(day) + "forgive it\n", head.format(today()) + "forgive it\n"), got[:120])
        fx.select("")
        fx.clear_clipboard()
        fx.shortcut()
        got = fx.copied()
        check("front matter: the shortcut includes it", got in (head.format(day) + article, head.format(today()) + article), (got or "")[:80])
        fx.popup()
        d.find_element(By.ID, "frontMatter").click()
        check("front matter: unticking it in the popup takes it off again", wait(lambda: fx.preview() == article, 5))
        check("front matter: and that is saved", (fx.store().get("settings") or {}).get("frontMatter") is False)

        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "template").get_attribute("value") != "", 4)
        box = d.find_element(By.ID, "template")
        box.send_keys(Keys.CONTROL, "a")
        box.send_keys("Source: {url}")
        check("front matter: a typed template is saved",
              wait(lambda: (fx.store().get("settings") or {}).get("frontMatterTemplate") == "Source: {url}", 4)
              and wait(lambda: d.find_element(By.ID, "templateState").text == "Saved", 3))
        fx.settings(frontMatter=True)
        fx.popup()
        same("front matter: a template that is not YAML is used as it is", fx.preview(), f"Source: {BASE}/article.html\n\n" + article)
        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "templateReset").is_enabled(), 4)
        d.find_element(By.ID, "templateReset").click()
        check("front matter: Reset brings the default back",
              wait(lambda: (fx.store().get("settings") or {}).get("frontMatterTemplate") == default_template, 4)
              and d.find_element(By.ID, "template").get_attribute("value") == default_template)

        fx.settings(frontMatterTemplate=TRICKY_TEMPLATE)
        fx.open(srv.url("tricky.html"))
        grant(fx)
        fx.popup()
        got = fx.preview()
        tail = got[len(TRICKY_HEAD):] if got.startswith(TRICKY_HEAD) else ""
        same("front matter: quotes, colons and # in a title are made safe for YAML", got[:len(TRICKY_HEAD)], TRICKY_HEAD)
        m = re.match(r"Clipped (\d{4}-\d\d-\d\d) at (\d\d:\d\d) \((\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\d\) from Tom's \"Tide\": notes #1\n\n", tail)
        check("front matter: date, time and datetime outside the YAML block",
              bool(m) and m.group(1) == m.group(3) and m.group(2) == m.group(4) and m.group(1) in (day, today()), tail[:90])
        check("front matter: then the article, starting with its title",
              bool(m) and tail[m.end():].startswith("# Tom's \"Tide\": notes #1\n\nThese are working notes"), tail[:140])
        check("file name: no quotes, colon or # in it", d.find_element(By.ID, "file").text == "Tom's Tide notes 1.md",
              d.find_element(By.ID, "file").text)
        fx.to_ext()
        d.find_element(By.ID, "save").click()
        check("file name: Firefox saves it under exactly that name", fx.saved("Tom's Tide notes 1.md") == got, fx.saved_names())
        clear_downloads(fx)
        fx.settings(frontMatter=False, frontMatterTemplate=default_template)

        # ------------------------------------------------ frames
        fx.open(srv.url("frames.html"))
        fx.js(f"document.getElementById('cross').src = 'http://{OTHER_HOST}:{PORT}/frame-inner.html';")
        time.sleep(1.0)
        for frame in ("#same", "#cross"):
            fx.to_page()
            d.switch_to.frame(d.find_element(By.CSS_SELECTOR, frame))
            d.execute_script("const s = getSelection(); s.removeAllRanges(); s.selectAllChildren(document.getElementById('inner'));")
            d.switch_to.default_content()
            fx.clear_clipboard()
            ok = fx.menu_click("#inner", MENU_SELECTION, frame=frame)
            got = fx.copied()
            if frame == "#same":
                same("frames: a selection inside a frame of the same site keeps its formatting", got, "Frame text with **bold** words.\n")
            else:
                same("frames: a selection inside a frame from another site comes as plain text", got, "Frame text with bold words.\n")
            check(f"frames: menu entry was there in {frame}", ok is True)
            fx.to_page()
            d.switch_to.frame(d.find_element(By.CSS_SELECTOR, frame))
            d.execute_script("getSelection().removeAllRanges();")
            d.switch_to.default_content()
            time.sleep(0.3)

        # ------------------------------------------------ pages without an article
        fx.open(srv.url("links.html"))
        grant(fx)
        fx.popup()
        same("a page of links: clipped as it is", fx.preview(), f"# Start\n\n[Alpha]({BASE}/a) [Beta]({BASE}/b)\n")
        fx.open(srv.url("gallery.html"))
        grant(fx)
        fx.popup()
        same("no article (only pictures): falls back to the whole page", fx.preview(),
             f"# Harbor photos\n\n![The quay at low tide]({BASE}/img/quay.jpg) ![The lighthouse]({BASE}/img/lighthouse.jpg)\n")
        check("no article: the popup says so, and shows Whole page as the mode",
              d.find_element(By.ID, "note").is_displayed() and "whole page" in d.find_element(By.ID, "note").text
              and d.find_element(By.CSS_SELECTOR, '#mode button[data-mode="page"]').get_attribute("aria-checked") == "true")
        fx.open(srv.url("empty.html"))
        grant(fx)
        fx.popup()
        check("empty page: the popup says there is nothing to clip",
              d.find_element(By.ID, "error").is_displayed() and "nothing to clip" in d.find_element(By.ID, "error").text
              and not d.find_element(By.ID, "copy").is_enabled(), d.find_element(By.ID, "error").text)
        fx.open(srv.url("drawing.svg"))
        grant(fx)
        fx.popup()
        check("an SVG file: the popup says it only works on web pages",
              d.find_element(By.ID, "error").is_displayed() and "kind of document" in d.find_element(By.ID, "error").text,
              d.find_element(By.ID, "error").text)

        # ------------------------------------------------ a very long article, clipped with the shortcut
        n = 6000
        fx.open(srv.url(f"big.html?n={n}"))
        fx.clear_clipboard()
        started = time.time()
        fx.shortcut()
        got = fx.copied(60)
        took = time.time() - started
        same(f"long article: {n} paragraphs arrive complete on the clipboard", got, big_markdown(n, BASE))
        check("long article: in reasonable time", took < 30, f"{took:.1f} s")

        # ------------------------------------------------ strict Content-Security-Policy page
        fx.open(srv.url("article.html?csp=strict"))
        blocked = fx.js("""
          const s = document.createElement('style'); s.textContent = '#intro { outline: 5px solid red }'; document.head.append(s);
          return getComputedStyle(document.getElementById('intro')).outlineStyle;""")
        check("CSP page really blocks injected styles", blocked == "none", blocked)
        fx.clear_clipboard()
        fx.shortcut()
        same("strict CSP: the shortcut still clips", fx.copied(), article)
        style = wait(lambda: fx.js("""
          const t = document.querySelector('[data-excerpt-toast]'); if (!t) return null;
          const s = getComputedStyle(t); return [s.position, s.backgroundColor, t.matches(':popover-open')];"""), 4)
        check("strict CSP: the confirmation is styled and on top", style == ["fixed", "rgb(22, 22, 26)", True], style)

        # ------------------------------------------------ a page served with "Content-Security-Policy: sandbox"
        fx.open(srv.url("article.html?csp=sandbox"))
        check("sandboxed page has an opaque origin", fx.js("return window.origin") == "null")
        fx.clear_clipboard()
        fx.shortcut()
        same("sandboxed page: copy works", fx.copied(), article)
        fx.settings(quickAction="save")
        fx.shortcut()
        same("sandboxed page: saving works too (the add-on saves, the page may not)", fx.saved(FILE), article)
        clear_downloads(fx)
        fx.settings(quickAction="copy")

        # ------------------------------------------------ the one-time thank-you card
        fx.open(srv.url("article.html"))
        grant(fx)
        fx.api("await browser.storage.local.set({ stats: { clips: 24 } }); return true;")
        fx.popup()
        check("thank-you card: not before 25 clips", not d.find_element(By.ID, "supportCard").is_displayed())
        d.find_element(By.ID, "copy").click()
        wait(lambda: fx.clips() == 25, 3)
        fx.popup()
        card = d.find_element(By.ID, "supportCard")
        check("thank-you card: appears once 25 pages are clipped, inside the popup only",
              card.is_displayed() and "clipped 25 pages" in card.text, card.text[:60])
        check("thank-you card: the first one asks for a rating, with a link to Excerpt's AMO page",
              card.find_element(By.CSS_SELECTOR, "a[data-rate-ask]").get_attribute("href")
              == "https://addons.mozilla.org/firefox/addon/excerpt-markdown-web-clipper/" and "rating on Firefox Add-ons" in card.text, card.text)
        [b for b in card.find_elements(By.CSS_SELECTOR, "button") if b.text == "Don't ask again"][0].click()
        check("thank-you card: Don't ask again is remembered", wait(lambda: (fx.store().get("supportNudge") or {}).get("optOut") is True, 3))
        fx.popup()
        time.sleep(0.4)
        check("thank-you card: and it stays away", not d.find_element(By.ID, "supportCard").is_displayed())

        # ------------------------------------------------ a page Firefox keeps add-ons out of
        fx.open("about:addons")
        fx.popup()
        check("blocked page: the popup explains",
              d.find_element(By.ID, "error").is_displayed() and "doesn't let add-ons" in d.find_element(By.ID, "error").text,
              d.find_element(By.ID, "error").text)
        fx.clear_clipboard()
        fx.shortcut()
        check("blocked page: the shortcut flags the toolbar button", wait(lambda: fx.badge() == "!", 3))
        check("blocked page: nothing is copied", fx.clipboard() is None)
        check("blocked page: the flag clears itself", wait(lambda: fx.badge() == "", 5))
    finally:
        fx.quit()


def session_ask(unpacked, srv):
    """Firefox set to ask where to save every file. A stand-in file picker answers at once and notes who asked."""
    fx = Fx(unpacked, prefs={"browser.download.useDownloadDir": False})
    article = expected("article.md")
    try:
        fx.open(srv.url("article.html"))
        fx.chrome("""
          const dir = arguments[0];
          const calls = [];
          const picker = {
            QueryInterface: ChromeUtils.generateQI(["nsIFilePicker"]),
            defaultString: "", defaultExtension: "", filterIndex: 0, displayDirectory: null,
            displaySpecialDirectory: "", addToRecentDocs: false, okButtonLabel: "", mode: 0,
            init(bc, title, mode) {
              let parent = null;
              try { parent = bc.currentWindowGlobal.documentURI.spec; } catch (e) { parent = null; }
              calls.push({ parent, mode });
            },
            appendFilters() {}, appendFilter() {}, appendRawFilter() {},
            get file() {
              const f = Cc["@mozilla.org/file/local;1"].createInstance(Ci.nsIFile);
              f.initWithPath(PathUtils.join(dir, this.defaultString));
              return f;
            },
            get fileURL() { return Services.io.newFileURI(this.file); },
            get domFileOrDirectory() { return null; },
            open(callback) {
              calls[calls.length - 1].name = this.defaultString;
              Services.tm.dispatchToMainThread(() => callback.done(Ci.nsIFilePicker.returnOK));
            },
          };
          const factory = { createInstance(iid) { return picker.QueryInterface(iid); } };
          Components.manager.QueryInterface(Ci.nsIComponentRegistrar)
            .registerFactory(Services.uuid.generateUUID(), "", "@mozilla.org/filepicker;1", factory);
          window.__excerptPicker = { picker, factory, calls };
        """, str(fx.downloads))

        def asked():
            return fx.chrome("return JSON.parse(JSON.stringify(window.__excerptPicker.calls))")

        fx.click_toolbar_button()
        wait(fx.panel_url, 5)
        wait(lambda: fx.panel_eval("content.document.getElementById('copy').disabled") is False, 6)
        fx.chrome("""
          const b = document.querySelector("browser.webextension-popup-browser");
          b.messageManager.loadFrameScript("data:," + encodeURIComponent("content.document.getElementById('save').click();"), false);
        """)
        same("ask: Save in the popup goes through Firefox's Save dialog and lands", fx.saved(FILE), article)
        calls = asked()
        check("ask: the dialog was offered the article's name, from the browser window",
              len(calls) == 1 and calls[0].get("name") == FILE and calls[0].get("parent") == "chrome://browser/content/browser.xhtml", calls)
        fx.close_panel()
        clear_downloads(fx)

        fx.settings(quickAction="save")
        fx.shortcut()
        same("ask: the shortcut's save asks too, and lands", fx.saved(FILE), article)
        calls = asked()
        check("ask: again from the browser window (the save is started by the page)",
              len(calls) == 2 and calls[1].get("name") == FILE and calls[1].get("parent") == "chrome://browser/content/browser.xhtml", calls)
        clear_downloads(fx)

        fx.open(srv.url("article.html?csp=sandbox"))
        fx.shortcut()
        same("ask: a sandboxed page is saved by the add-on itself", fx.saved(FILE), article)
        calls = asked()
        check("ask: and the dialog still gets the right name", len(calls) == 3 and calls[2].get("name") == FILE, calls)
    finally:
        fx.quit()


def session_idle(unpacked, srv):
    """Firefox stops an idle background page after 30 seconds (here: 1.5). Most right-clicks and
    shortcut presses in real use arrive while it is asleep and have to wake it."""
    fx = Fx(unpacked, prefs={"extensions.background.idle.timeout": 1500})
    article = expected("article.md")

    def asleep():
        return wait(lambda: fx.chrome(
            "return WebExtensionPolicy.getByID(arguments[0]).extension.backgroundState;", ADDON_ID) == "stopped", 20) is True
    try:
        fx.open(srv.url("article.html"))
        check("idle: the background page goes to sleep", asleep())
        labels = fx.menu_labels("#intro")
        check("idle: the menu entry is still there", labels == [MENU_PAGE], labels)
        check("idle: asleep before the shortcut", asleep())
        fx.clear_clipboard()
        fx.shortcut()
        same("idle: the shortcut wakes it and the article is copied", fx.copied(), article)
        check("idle: asleep again before the menu", asleep())
        fx.clear_clipboard()
        fx.menu_click("#intro", MENU_PAGE)
        same("idle: the menu wakes it and the article is copied", fx.copied(), article)
        fx.settings(quickAction="save")
        fx.select(SELECTIONS[0][1])
        check("idle: asleep again before saving", asleep())
        fx.menu_click("#intro strong", MENU_SELECTION)
        same("idle: saving a selection from the menu works after a wake-up too", fx.saved(FILE), SELECTIONS[0][2])
        check("idle: asleep before the popup", asleep())
        fx.click_toolbar_button()
        wait(fx.panel_url, 5)
        wait(lambda: fx.panel_eval("content.document.getElementById('copy').disabled") is False, 8)
        same("idle: the popup wakes it for its preview", fx.panel_eval("content.document.getElementById('preview').value"), SELECTIONS[0][2])
        fx.close_panel()
        fx.select("")
        check("idle: asleep before the link shortcut", asleep())
        fx.clear_clipboard()
        fx.shortcut("l")
        same("idle: Alt+Shift+L wakes it and the page's link is copied", fx.copied(), LINK)
        fx.open(srv.url("title.html"))
        check("idle: asleep before a link is right-clicked", asleep())
        fx.clear_clipboard()
        check("idle: the entry for links is there", fx.menu_click("#plain", MENU_LINK) is True)
        same("idle: and the link is copied", fx.copied(), f"[How tidal clocks work]({BASE}/article.html)")
    finally:
        fx.quit()


MENU_LINK = "Copy link as Markdown"
LINK = f"[{TITLE}]({BASE}/article.html)"
TRICKY_TITLE = "Notes on \\*args, \\[brackets\\], snake_case, \\_private\\_ & the \\<template> tag: 100% \"done\"?"
OTHER = f"http://{OTHER_HOST}:{PORT}"
GALLERY = "A Gallery of Tide Dials"
GALLERY_DIR = "A%20Gallery%20of%20Tide%20Dials.assets"  # the folder's name as a Markdown address


def as_address(name):
    """A file or folder name the way Excerpt writes it into a Markdown address."""
    return re.sub(r"[%#?()<>\[\]\s]", lambda m: "%%%02X" % ord(m.group(0)), name)


# The eight pictures of pictures.html that arrive: file next to the note, and the address the server answers on.
GALLERY_FILES = {
    "dial.png": "/pic/dial.png", "photo.png": "/pic/photo", "same.png": "/pic/a/same.png", "same-2.png": "/pic/b/same.png",
    "other.png": "/pic/other.png", "thumb (small).png": "/pic/thumb (small).png", "guarded.png": "/pic/guarded.png",
    "jpeg-no-ending.jpg": "/pic/jpeg-no-ending",
}

# (text, address, the Markdown link that must come out)
LINK_CASES = [
    ("How Tidal Clocks Work", "https://example.com/tidal", "[How Tidal Clocks Work](https://example.com/tidal)"),
    ("a [b] *c* `d` e\\f", "https://e.com/", "[a \\[b\\] \\*c\\* \\`d\\` e\\\\f](https://e.com/)"),
    ("snake_case and __init__.py", "https://e.com/", "[snake_case and \\_\\_init\\_\\_.py](https://e.com/)"),
    ("_private_ field", "https://e.com/", "[\\_private\\_ field](https://e.com/)"),
    ("The <template> element, and a < b", "https://e.com/", "[The \\<template> element, and a < b](https://e.com/)"),
    ("Tide", "https://en.wikipedia.org/wiki/Tide_(disambiguation)?a=b c",
     "[Tide](https://en.wikipedia.org/wiki/Tide_%28disambiguation%29?a=b%20c)"),
    ("  A\n  title\twith   gaps ", "https://e.com/", "[A title with gaps](https://e.com/)"),
    ("", "https://e.com/x", "<https://e.com/x>"),
    ("https://e.com/x", "https://e.com/x", "<https://e.com/x>"),
    ("Title", "", ""),
    ("", "not a url", "[not a url](not%20a%20url)"),
    ("Add-ons Manager", "about:addons", "[Add-ons Manager](about:addons)"),
]


def tree(fx):
    """Every saved file, as its path inside the downloads folder."""
    return sorted(str(p.relative_to(fx.downloads)).replace(os.sep, "/") for p in fx.downloads.rglob("*") if p.is_file())


def listed(fx):
    """File names in Firefox's list of downloads (asked from the add-on's page, which may look once it has the permission)."""
    got = fx.api("return (await browser.downloads.search({})).map((i) => i.filename.split(/[\\\\/]/).pop());")
    return sorted(got) if isinstance(got, list) else got


def fetched(srv, since=0):
    """Paths Firefox's download manager asked the test server for, in order, with the Referer it sent."""
    return [(path, referer) for path, referer, download in srv.pictures[since:] if download]


def popup_height(fx):
    fx.to_ext()
    return fx.d.execute_script("return document.body.offsetHeight")


def session_link(unpacked, srv):
    """Copy a Markdown link: to the page (popup, shortcut) and to a link on a page (right-click menu)."""
    fx = Fx(unpacked, hosts=[OTHER_HOST])
    d = fx.d
    try:
        # ------------------------------------------------ the popup, opened for real
        fx.open(srv.url("article.html"))
        before_html = fx.js("return document.documentElement.outerHTML")
        fx.click_toolbar_button()
        wait(fx.panel_url, 5)
        shown = wait(lambda: fx.panel_eval("content.document.getElementById('linkText').textContent") == LINK, 6)
        check("real popup: shows the page as a Markdown link, named like the clip and not like the tab", shown is True,
              fx.panel_eval("content.document.getElementById('linkText').textContent"))
        size = fx.panel_eval("[content.document.body.offsetHeight, content.scrollMaxY]")
        check("real popup: with the link row it fits in Firefox's 600px without scrolling",
              isinstance(size, list) and size[0] <= 600 and size[1] == 0, size)
        check("real popup: Copy still has the focus, so Enter copies the clip as before",
              fx.panel_eval("content.document.activeElement && content.document.activeElement.id") == "copy")
        fx.clear_clipboard()
        fx.focus_panel()
        fx.chrome("""
          const b = document.querySelector("browser.webextension-popup-browser");
          b.messageManager.loadFrameScript("data:," + encodeURIComponent("content.document.getElementById('copyLink').focus();"), false);
        """)
        wait(lambda: fx.panel_eval("content.document.activeElement && content.document.activeElement.id") == "copyLink", 3)
        fx.press(Keys.ENTER)
        same("real popup: Copy page link puts the link on the clipboard", fx.copied(), LINK)
        check("real popup: and says so", wait(lambda: "Copied page link as Markdown" in (fx.panel_eval("content.document.getElementById('toast').textContent") or ""), 3))
        fx.close_panel()

        # ------------------------------------------------ the popup as a tab
        fx.popup()
        wait(lambda: d.find_element(By.ID, "copyLink").is_enabled(), 5)
        button = d.find_element(By.ID, "copyLink")
        check("popup: the link row shows the link, and the button's tooltip names the shortcut",
              d.find_element(By.ID, "linkText").text == LINK and wait(lambda: "Alt+Shift+L" in button.get_attribute("title"), 3) is True,
              (d.find_element(By.ID, "linkText").text, button.get_attribute("title")))
        check("popup: the help line is as short as before, one line", d.find_element(By.ID, "hint").size["height"] < 24
              and d.find_element(By.ID, "hint").text == "Without this popup: right-click a page or a selection, or press Alt+Shift+M.",
              d.find_element(By.ID, "hint").text)
        fx.clear_clipboard()
        fx.to_ext()
        button.click()
        same("popup: Copy page link copies it", fx.copied(), LINK)
        fx.to_ext()
        check("popup: button and toast confirm",
              "Copied" in button.text and d.find_element(By.ID, "toast").text == "✓ Copied page link as Markdown",
              (button.text, d.find_element(By.ID, "toast").text))
        check("a copied link is not counted as a clip", fx.clips() == 0, fx.clips())

        # Room: Firefox shows 600px of a popup. The states that add a line of their own.
        base = popup_height(fx)
        d.execute_script("document.getElementById('obsidianNote').hidden = false;")
        sent = popup_height(fx)
        d.execute_script("const n = document.getElementById('note'); n.hidden = false;"
                         "n.textContent = 'Nothing here reads like an article, so this is the whole page.';")
        both = popup_height(fx)
        d.execute_script("document.getElementById('obsidianNote').hidden = true; document.getElementById('note').hidden = true;"
                         "const e = document.getElementById('error'); e.hidden = false;"
                         "e.textContent = \"Firefox doesn't let add-ons read this page. Open a regular website and try again.\";")
        error = popup_height(fx)
        hint_gone = not d.find_element(By.ID, "hint").is_displayed()
        d.execute_script("document.getElementById('error').hidden = true;")
        check("popup: fits in 600px, also after Send to Obsidian, with the whole-page note and with an error",
              max(base, sent, both, error) <= 600 and hint_gone and d.find_element(By.ID, "hint").is_displayed(),
              {"base": base, "sent": sent, "both": both, "error": error})

        got = d.execute_script("return arguments[0].map(([t, u]) => ExcerptLink.markdown(t, u));", [[t, u] for t, u, _ in LINK_CASES])
        wrong = [(t, u, g) for (t, u, want), g in zip(LINK_CASES, got) if g != want]
        check(f"link text and address are made safe for Markdown ({len(LINK_CASES)} cases)", not wrong, wrong)

        # ------------------------------------------------ the shortcut, pressed for real
        fx.clear_clipboard()
        fx.shortcut("l")
        same("shortcut: Alt+Shift+L copies a link to the page", fx.copied(), LINK)
        check("shortcut: the page confirms it", wait(lambda: fx.toast() == "✓ Copied page link as Markdown", 4),
              (fx.toast() or "").encode("ascii", "replace").decode())
        check("shortcut: the confirmation goes away, and the page is as it was",
              wait(lambda: fx.toast() is None, 5) and fx.js("return document.documentElement.outerHTML") == before_html)
        fx.select(SELECTIONS[0][1])
        fx.clear_clipboard()
        fx.shortcut("l")
        same("shortcut: with text selected it is still the page's link", fx.copied(), LINK)
        fx.select("")
        check("still no clip counted", fx.clips() == 0, fx.clips())
        check("no access to websites and no new permission for any of this",
              (lambda p: p.get("origins") == [] and sorted(p.get("permissions", [])) == ["activeTab", "menus", "scripting", "storage"])(
                  fx.api("return (await browser.permissions.getAll());")))

        # ------------------------------------------------ links on a page, right-clicked for real
        fx.open(srv.url("title.html"))
        check("no access to this page yet", fx.has_active_tab() is False)
        links = [
            ("a plain link", "#plain", f"[How tidal clocks work]({BASE}/article.html)"),
            ("a link with Markdown characters in its text and its address", "#marked",
             f"[A \\[bracketed\\] \\*starred\\* link]({BASE}/links.html?q=%28a%20b%29#top)"),
            ("a link whose text is its address", "#bare", f"<{BASE}/extras.html>"),
            ("a picture that is a link takes the picture's description", "#picture img", f"[The brass dial]({BASE}/gallery.html)"),
            ("a mail link", "#mail", "[Write to the harbor office](mailto:harbor@example.com)"),
        ]
        for name, css, want in links:
            wait(lambda: fx.toast() is None, 5)
            labels = fx.menu_labels(css)
            fx.clear_clipboard()
            fx.menu_click(css, MENU_LINK)
            got = fx.copied()
            same("menu: " + name, got, want)
            if css == "#plain":
                check("menu: on a link there is one entry, Copy link", labels == [MENU_LINK], labels)
                check("menu: the page confirms it", wait(lambda: fx.toast() == "✓ Copied link as Markdown", 4),
                      (fx.toast() or "").encode("ascii", "replace").decode())
        fx.select("sel.selectAllChildren(document.body);")
        labels = fx.menu_labels("#plain")
        check("menu: a link inside selected text offers both, the selection and the link", sorted(labels) == sorted([MENU_SELECTION, MENU_LINK]), labels)
        fx.select("")
        labels = fx.menu_labels("p")
        check("menu: next to the links, on the page itself, it is Clip page alone as before", labels == [MENU_PAGE], labels)
        wait(lambda: fx.toast() is None, 5)
        fx.clear_clipboard()
        fx.shortcut("l")
        same("shortcut: a title full of Markdown characters is copied so that it reads as plain text",
             fx.copied(), f"[{TRICKY_TITLE}]({BASE}/title.html)")
        check("nothing was clipped or counted along the way", fx.clips() == 0, fx.clips())

        # ------------------------------------------------ a link inside a frame from another site
        fx.open(srv.url("frames.html"))
        fx.js(f"document.getElementById('cross').src = 'http://{OTHER_HOST}:{PORT}/frame-inner.html';")
        time.sleep(1.0)
        for frame, host in (("#same", BASE), ("#cross", OTHER)):
            wait(lambda: fx.toast() is None, 5)
            fx.clear_clipboard()
            ok = fx.menu_click("#framelink", MENU_LINK, frame=frame)
            same(f"frames: a link inside {frame} is copied with the frame's own address", fx.copied(), f"[A link inside the frame]({host}/article.html)")
            check(f"frames: the entry was there in {frame}, and the page around it confirms",
                  ok is True and wait(lambda: fx.toast() == "✓ Copied link as Markdown", 4) is True)

        # ------------------------------------------------ a page Firefox keeps add-ons out of
        fx.open("about:addons")
        grant(fx)
        fx.popup(wait_ready=False)
        wait(lambda: d.find_element(By.ID, "error").is_displayed(), 6)
        check("blocked page: no clip, but its link can still be copied",
              wait(lambda: d.find_element(By.ID, "linkText").text == "[Add-ons Manager](about:addons)", 5) is True
              and d.find_element(By.ID, "copyLink").is_enabled() and not d.find_element(By.ID, "copy").is_enabled(),
              d.find_element(By.ID, "linkText").text)
        check("blocked page: the popup with its explanation still fits in 600px", popup_height(fx) <= 600, popup_height(fx))
        fx.clear_clipboard()
        fx.shortcut("l")
        same("blocked page: the shortcut copies the link all the same", fx.copied(), "[Add-ons Manager](about:addons)")
        check("blocked page: with no page to show it in, the toolbar button confirms with a check mark", wait(lambda: fx.badge() == "✓", 3),
              (fx.badge() or "").encode("ascii", "replace").decode())
        check("blocked page: and it clears itself", wait(lambda: fx.badge() == "", 5))
    finally:
        fx.quit()


def session_images(unpacked, srv):
    """Save a clip's images next to the note. Firefox's own question about downloads is answered for real."""
    fx = Fx(unpacked, hosts=[OTHER_HOST], prefs={"security.notification_enable_delay": 0})
    d = fx.d
    plain = expected("pictures.md")
    saved = expected("pictures-saved.md")
    note = GALLERY + ".md"
    folder = GALLERY + ".assets"

    def allowed():
        return fx.api("return await browser.permissions.contains({permissions: ['downloads']});")

    def setting(name):
        return fx.api(f"return (await ExcerptSettings.load())[{json.dumps(name)}];")

    def options():
        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "saveEg").text != "", 5)

    def save_in_popup(page=None, mode=None, timeout=10):
        """Open the popup on the page, press Save, and hand back the toast it ends with."""
        if page:
            fx.open(srv.url(page))
            grant(fx)
        fx.popup()
        if mode:
            fx.popup_mode(mode)
        fx.to_ext()
        d.find_element(By.ID, "save").click()
        wait(lambda: d.find_element(By.ID, "toast").text.startswith(("✓ Saved", "Could not")), timeout)
        return d.find_element(By.ID, "toast").text

    try:
        # ------------------------------------------------ settings: off, asked, refused, allowed
        fx.to_ext()
        wait(lambda: d.find_element(By.ID, "saveEg").text != "", 5)
        box = d.find_element(By.ID, "saveImages")
        check("settings: saving images is off for a new user, and its folder box is switched off with it",
              not box.is_selected() and not d.find_element(By.ID, "saveFolder").is_enabled()
              and d.find_element(By.ID, "saveEg").text.startswith("Off: Save writes the note alone"), d.find_element(By.ID, "saveEg").text)
        check("no permission to download files until the user asks for this",
              allowed() is False and fx.api("return typeof (await browser.runtime.getBackgroundPage()).browser.downloads;") == "undefined")
        fx.to_ext()
        box.click()
        p = wait(lambda: fx.permission_prompt(), 8)
        texts = " | ".join(p["texts"]) if isinstance(p, dict) else ""
        check("settings: ticking the box makes Firefox ask, and the question is about downloads only",
              "ownload" in texts and "website" not in texts.lower() and "all your data" not in texts.lower(), texts)
        fx.answer_permission(False)
        fx.to_ext()
        check("settings: refused, the box is off again and says why",
              wait(lambda: d.find_element(By.ID, "saveImagesNote").is_displayed(), 5) is True and not box.is_selected()
              and d.find_element(By.ID, "saveImagesNote").text.startswith("Not turned on:")
              and allowed() is False and setting("saveImages") is False, d.find_element(By.ID, "saveImagesNote").text)
        fx.to_ext()
        box.click()
        wait(lambda: fx.permission_prompt(), 8)
        fx.answer_permission(True)
        check("settings: allowed, it is on", wait(lambda: setting("saveImages") is True, 5) is True and allowed() is True)
        fx.to_ext()
        check("settings: the box stays ticked, the folder box opens, and an example says where things go",
              wait(lambda: d.find_element(By.ID, "saveFolder").is_enabled(), 4) is True and box.is_selected()
              and not d.find_element(By.ID, "saveImagesNote").is_displayed()
              and d.find_element(By.ID, "saveEg").text == f'A clip of "{TITLE}" is saved as {TITLE}.md in your downloads folder, '
              f"with its pictures in the folder {TITLE}.assets next to it.", d.find_element(By.ID, "saveEg").text)
        perms = fx.api("return (await browser.permissions.getAll());")
        check("the one new permission is downloads; still no access to websites",
              perms.get("origins") == [] and sorted(perms.get("permissions", [])) == ["activeTab", "downloads", "menus", "scripting", "storage"], perms)

        # ------------------------------------------------ the helpers, in the real background page
        cases = {
            "safe": ['a"b%c*d/e:f<g>h?i\\j|k', "  ..Title.. . ", "con", "NUL.md", "console", "Tom's Tide, notes #1 (draft) & more!",
                     "a\u200b\u00adb\u00a0c\td"],
            "names": ["https://e.com/img/photo.JPG", "https://e.com/a/dial.svg?v=3#x", "https://e.com/My%20Photo%20(1).png",
                      "https://e.com/user-attachments/assets/3f2c-99", "https://e.com/", "https://e.com/1*abc:def%25.png",
                      "https://e.com/50%zz.gif", "https://e.com/con.png"],
            "kinds": ["image/png", "image/svg+xml; charset=utf-8", "image/heic", "", "application/octet-stream", "text/html", "application/json"],
            "referers": [["https://e.com/a/b?x=1#frag", "https://e.com/img/a.png"], ["https://e.com/a/b?x=1", "https://cdn.other.com/a.png"],
                         ["https://e.com/a", "http://e.com/a.png"], ["file:///C:/x.html", "https://e.com/a.png"],
                         ["https://user:pw@e.com/a", "https://e.com/a.png"]],
            "text": "![a](https://e.com/a.png) `![b](https://e.com/a.png)`\n```\n![c](https://e.com/a.png)\n```\n[d](https://e.com/a.png) ![e \\[x\\]](https://e.com/a.png)",
            "messages": [[0, 0], [3, 3], [1, 1], [2, 5], [0, 4], [0, 1]],
        }
        units = fx.api(f"""
          const bg = await browser.runtime.getBackgroundPage();
          const c = {json.dumps(cases)};
          return {{
            safe: c.safe.map((s) => bg.safeName(s)),
            names: c.names.map((s) => {{ const n = bg.imageName(s); return n.stem + "|" + n.ext; }}),
            kinds: c.kinds.map((s) => {{ const k = bg.kindOf(s); return k.ok + "|" + k.ext; }}),
            referers: c.referers.map(([p, i]) => bg.refererFor(p, i)),
            text: bg.mapImages(c.text, (a) => "X"),
            messages: c.messages.map(([images, wanted]) => bg.savedMessage({{ name: "T.md", images, wanted }})),
          }};""")
        want = {
            "safe": ["a b c d e f g h i j k", "Title", "_con", "_NUL.md", "console", "Tom's Tide, notes #1 (draft) & more!", "a b c d"],
            "names": ["photo|.jpg", "dial|.svg", "My Photo (1)|.png", "3f2c-99|", "image|", "1-abc-def|.png", "50-zz|.gif", "_con|.png"],
            "kinds": ["true|png", "true|svg", "true|", "true|", "true|", "false|", "false|"],
            "referers": ["https://e.com/a/b?x=1", "https://e.com/", None, None, "https://e.com/a"],
            "text": "![a](X) `![b](https://e.com/a.png)`\n```\n![c](https://e.com/a.png)\n```\n[d](https://e.com/a.png) ![e \\[x\\]](X)",
            "messages": ["Saved T.md", "Saved with its 3 images: T.md", "Saved with its image: T.md", "Saved with 2 of 5 images: T.md",
                         "Saved, but its 4 images could not be fetched: T.md", "Saved, but its image could not be fetched: T.md"],
        }
        for key in want:
            check(f"helpers: {key}", isinstance(units, dict) and units.get(key) == want[key], isinstance(units, dict) and units.get(key))

        # ------------------------------------------------ Save in the popup
        fx.open(srv.url("pictures.html"))
        grant(fx)
        before_html = fx.js("return document.documentElement.outerHTML")
        fx.popup()
        same("popup: the preview is as always, pictures as web addresses", fx.preview(), plain)
        mark = len(srv.pictures)
        fx.to_ext()
        d.find_element(By.ID, "save").click()
        same("save: the note points at the pictures next to it", fx.saved(note, 12), saved.replace("{A}", GALLERY_DIR))
        fx.to_ext()
        check("save: the popup says how many pictures came along",
              wait(lambda: d.find_element(By.ID, "toast").text == f"✓ Saved with 8 of 10 images: {note}", 4) is True, d.find_element(By.ID, "toast").text)
        check("save: the note, and a folder named after it with the eight pictures",
              tree(fx) == sorted([note] + [f"{folder}/{name}" for name in GALLERY_FILES]), tree(fx))
        wrong = [name for name, path in GALLERY_FILES.items()
                 if not (fx.downloads / folder / name).exists() or (fx.downloads / folder / name).read_bytes() != png(*PICTURES[path][1])]
        check("save: every file is the picture its name says, byte for byte", not wrong, wrong)
        asked = fetched(srv, mark)
        paths = [p for p, _ in asked]
        check("save: each picture was fetched once, also the one the page shows twice",
              all(paths.count(p) == 1 for p in ("/pic/dial.png", "/pic/a/same.png", "/pic/b/same.png", "/pic/other.png",
                                               "/pic/thumb (small).png", "/pic/guarded.png", "/pic/gone.png", "/pic/page.png")), paths)
        check("save: a picture without a file ending is fetched again under the right one only when the guess (jpg) was wrong",
              paths.count("/pic/photo") == 2 and paths.count("/pic/jpeg-no-ending") == 1, paths)
        referers = dict(asked)
        check("save: a picture of the same site is told the page, one from elsewhere only the site",
              referers.get("/pic/dial.png") == f"{BASE}/pictures.html" and referers.get("/pic/other.png") == f"{BASE}/", referers)
        check("save: Firefox's list of downloads shows the note, not its pictures", wait(lambda: listed(fx) == [note], 4), listed(fx))
        check("save: counted as one clip, and the page is as it was",
              wait(lambda: fx.clips() == 1, 3) is True and fx.js("return document.documentElement.outerHTML") == before_html, fx.clips())

        # ---- the same page again: nothing is overwritten
        fx.to_ext()
        d.find_element(By.ID, "save").click()
        again = GALLERY + "(1).md"
        numbered = re.sub(r"\{A\}/([^)]*?)(\.\w+)\)", r"{A}/\1%281%29\2)", saved).replace("{A}", GALLERY_DIR)
        same("save again: Firefox numbers the second note and its pictures, and the note points at its own", fx.saved(again, 12), numbered)
        check("save again: the first note and its pictures are untouched",
              (fx.downloads / note).read_text(encoding="utf-8") == saved.replace("{A}", GALLERY_DIR) and len(tree(fx)) == 18
              and (fx.downloads / folder / "dial(1).png").exists(), tree(fx))
        clear_downloads(fx)

        # ---- what the user took out of the preview is not fetched
        fx.popup()
        fx.to_ext()
        edited = plain.replace(f"From another site: ![From elsewhere]({OTHER}/pic/other.png)\n\n", "") + "My own note.\n"
        d.execute_script("const p = document.getElementById('preview'); p.value = arguments[0]; p.dispatchEvent(new Event('input'));", edited)
        mark = len(srv.pictures)
        d.find_element(By.ID, "save").click()
        want = saved.replace("{A}", GALLERY_DIR).replace(f"From another site: ![From elsewhere]({GALLERY_DIR}/other.png)\n\n", "") + "My own note.\n"
        same("edited: Save takes the text as the user left it", fx.saved(note, 12), want)
        check("edited: a picture that was taken out is not fetched",
              "/pic/other.png" not in [p for p, _ in fetched(srv, mark)] and f"{folder}/other.png" not in tree(fx) and len(tree(fx)) == 8, tree(fx))
        fx.to_ext()
        check("edited: and the count follows", wait(lambda: d.find_element(By.ID, "toast").text == f"✓ Saved with 7 of 9 images: {note}", 4) is True,
              d.find_element(By.ID, "toast").text)
        clear_downloads(fx)

        # ------------------------------------------------ a folder of the user's choice
        options()
        field = d.find_element(By.ID, "saveFolder")
        field.send_keys("Clips\\Web: 2026/")
        d.execute_script("document.getElementById('saveFolder').blur();")  # the field is left: it shows what was kept
        check("settings: the folder is cleaned up to something every system takes",
              wait(lambda: setting("saveFolder") == "Clips/Web 2026", 4) is True and wait(lambda: field.get_attribute("value") == "Clips/Web 2026", 3) is True
              and "the folder Clips/Web 2026 in your downloads" in d.find_element(By.ID, "saveEg").text,
              (setting("saveFolder"), d.find_element(By.ID, "saveEg").text))
        said = save_in_popup()
        check("folder: note and pictures go into it", wait(lambda: f"Clips/Web 2026/{note}" in tree(fx), 6) is True
              and tree(fx) == sorted([f"Clips/Web 2026/{note}"] + [f"Clips/Web 2026/{folder}/{name}" for name in GALLERY_FILES])
              and said == f"✓ Saved with 8 of 10 images: {note}", (said, tree(fx)))
        same("folder: the note still points at the folder right next to it",
             (fx.downloads / "Clips/Web 2026" / note).read_text(encoding="utf-8"), saved.replace("{A}", GALLERY_DIR))
        fx.settings(saveFolder="")
        clear_downloads(fx)

        # ------------------------------------------------ the right-click menu and the shortcut, set to save
        fx.settings(quickAction="save")
        fx.clear_clipboard()
        fx.menu_click("h1", MENU_PAGE)
        same("menu: Clip page saves the note with its pictures", fx.saved(note, 12), saved.replace("{A}", GALLERY_DIR))
        check("menu: the page says what was saved", wait(lambda: fx.toast() == f"✓ Saved with 8 of 10 images: {note}", 5),
              (fx.toast() or "").encode("ascii", "replace").decode())
        check("menu: eight pictures again, and the clipboard is left alone", len(tree(fx)) == 9 and fx.clipboard() is None, tree(fx))
        clear_downloads(fx)
        wait(lambda: fx.toast() is None, 5)
        fx.select("const r = document.createRange(); r.selectNode(document.querySelector('a[href$=\".pdf\"]').parentNode); sel.addRange(r);")
        fx.shortcut()
        same("shortcut: a selection is saved with the one picture in it", fx.saved(note, 12),
             f"Inside a link: [![A \\[linked\\] thumbnail]({GALLERY_DIR}/thumb%20%28small%29.png)]({BASE}/downloads/dials.pdf)\n")
        check("shortcut: and only that picture is fetched", tree(fx) == sorted([note, f"{folder}/thumb (small).png"]), tree(fx))
        check("shortcut: the page says so", wait(lambda: fx.toast() == f"✓ Saved with its image: {note}", 5),
              (fx.toast() or "").encode("ascii", "replace").decode())
        fx.select("")
        fx.settings(quickAction="copy")
        clear_downloads(fx)

        # ------------------------------------------------ a title with characters Firefox's downloads refuse
        said = save_in_popup("title.html")
        odd = "Notes on args, brackets , snake_case, _private_ & the template tag 100 done"
        check("odd title: the note is saved under a name Firefox takes, with its picture",
              tree(fx) == sorted([odd + ".md", odd + ".assets/dial.png"]) and said == f"✓ Saved with its image: {odd}.md", (said, tree(fx)))
        check("odd title: and points at it", wait(lambda: (fx.downloads / (odd + ".md")).exists(), 3) is True
              and f"[![The brass dial]({as_address(odd)}.assets/dial.png)]({BASE}/gallery.html)" in (fx.downloads / (odd + ".md")).read_text(encoding="utf-8"),
              (fx.downloads / (odd + ".md")).read_text(encoding="utf-8")[-260:] if (fx.downloads / (odd + ".md")).exists() else None)
        clear_downloads(fx)

        # ------------------------------------------------ a picture that never finishes
        slow = "Two Pictures, One of Them Slow"
        fx.open(srv.url("slow.html"))
        grant(fx)
        fx.popup()
        fx.to_ext()
        started = time.time()
        d.find_element(By.ID, "save").click()
        busy = wait(lambda: d.find_element(By.ID, "save").text == "Saving..." and not d.find_element(By.ID, "save").is_enabled(), 3)
        text = fx.saved(slow + ".md", 30)
        took = time.time() - started
        check("slow picture: the button says it is busy meanwhile", busy is True)
        same("slow picture: the note is saved without it, that one keeps its web address", text,
             expected("slow-saved.md").replace("{A}", as_address(slow) + ".assets"))
        fx.to_ext()
        check("slow picture: after about 15 seconds, and the popup says one of two",
              12 <= took <= 22 and wait(lambda: d.find_element(By.ID, "toast").text == f"✓ Saved with 1 of 2 images: {slow}.md", 4) is True,
              (round(took, 1), d.find_element(By.ID, "toast").text))
        check("slow picture: nothing half-fetched is left on disk or in Firefox's list",
              wait(lambda: tree(fx) == sorted([slow + ".md", slow + ".assets/fast.png"]), 4) is True and slow + ".md" in listed(fx)
              and not any("slow" in n and n.endswith(".png") for n in listed(fx)), (tree(fx), listed(fx)))
        check("slow picture: the button is back", d.find_element(By.ID, "save").is_enabled() and "Saving" not in d.find_element(By.ID, "save").text)
        clear_downloads(fx)

        # ------------------------------------------------ "Keep images" off
        fx.settings(images=False)
        options()
        check("settings: with images switched off it says that there are none to save",
              d.find_element(By.ID, "saveImagesNote").is_displayed() and '"Keep images" is off' in d.find_element(By.ID, "saveImagesNote").text,
              d.find_element(By.ID, "saveImagesNote").text)
        said = save_in_popup("pictures.html")
        check("images off: the note is saved alone", tree(fx) == [note] and said == f"✓ Saved {note}"
              # the one "![" left is the example inside the page's code block, which is text
              and (fx.downloads / note).read_text(encoding="utf-8").count("![") == 1
              and "```md\n![The brass dial](" in (fx.downloads / note).read_text(encoding="utf-8"), (said, tree(fx)))
        fx.settings(images=True)
        clear_downloads(fx)

        # ------------------------------------------------ the permission taken back in Firefox itself
        options()
        check("settings: on, before it is taken back", d.find_element(By.ID, "saveImages").is_selected())
        fx.api("return await browser.permissions.remove({permissions: ['downloads']});")
        fx.to_ext()
        check("taken back: the settings page shows it as off, though the choice is remembered",
              wait(lambda: not d.find_element(By.ID, "saveImages").is_selected(), 4) is True and setting("saveImages") is True
              and d.find_element(By.ID, "saveEg").text.startswith("Off:"), d.find_element(By.ID, "saveEg").text)
        said = save_in_popup()
        same("taken back: Save writes the note alone, as it always did", fx.saved(note, 8), plain)
        check("taken back: no folder, no pictures, the old message", tree(fx) == [note] and said == f"✓ Saved {note}", (said, tree(fx)))
        clear_downloads(fx)
        fx.settings(quickAction="save")
        wait(lambda: fx.toast() is None, 5)
        fx.menu_click("h1", MENU_PAGE)
        same("taken back: the menu too", fx.saved(note, 8), plain)
        check("taken back: with its old message", wait(lambda: fx.toast() == f"✓ Saved {note}", 4), (fx.toast() or "").encode("ascii", "replace").decode())
        fx.settings(quickAction="copy")
        clear_downloads(fx)

        # ------------------------------------------------ on again, then off: the permission goes with it
        options()
        d.find_element(By.ID, "saveImages").click()
        wait(lambda: fx.permission_prompt(), 8)
        fx.answer_permission(True)
        check("on again", wait(lambda: allowed() is True, 5) is True and wait(lambda: d.find_element(By.ID, "saveImages").is_selected(), 3) is True)
        fx.to_ext()
        d.find_element(By.ID, "saveImages").click()
        check("switched off: the setting is off and Excerpt gives the permission back",
              wait(lambda: allowed() is False, 5) is True and setting("saveImages") is False
              and not d.find_element(By.ID, "saveFolder").is_enabled())
        said = save_in_popup()
        same("switched off: Save is the plain one again", fx.saved(note, 8), plain)
        check("switched off: one file", tree(fx) == [note] and said == f"✓ Saved {note}", (said, tree(fx)))
    finally:
        fx.quit()


def sent_links(srv):
    """The obsidian:// links Firefox has handed to the stand-in for Obsidian, oldest first."""
    return [parse_qs(urlparse(p).query).get("u", [""])[0] for p in srv.requests if p.startswith("/obsidian?")]


def encode(text):
    """JavaScript's encodeURIComponent."""
    return quote(text, safe="!'()*-._~")


def session_obsidian(unpacked, srv):
    """Send to Obsidian. Obsidian is not installed on the test machine: a stand-in registered in
    this throwaway profile receives the obsidian:// link instead (see Fx.stand_in_for_obsidian)."""
    fx = Fx(unpacked)
    d = fx.d
    article = expected("article.md")
    try:
        check("obsidian: the stand-in is registered for obsidian links", fx.stand_in_for_obsidian(srv) is True)
        fallback = fx.api("return ExcerptSettings.OBSIDIAN_FALLBACK;")
        tail = "&clipboard&content=" + encode(fallback)
        name = encode(TITLE)

        # ---- the popup, the first time
        fx.open(srv.url("article.html"))
        grant(fx)
        page_url = fx.d.current_url
        fx.popup()
        button = d.find_element(By.ID, "obsidian")
        check("popup: a Send to Obsidian button next to Copy and Save", button.text == "Send to Obsidian" and button.is_enabled()
              and [b.text for b in d.find_elements(By.CSS_SELECTOR, ".actions button")] == ["Copy Markdown", "Save .md file", "Send to Obsidian"],
              [b.text for b in d.find_elements(By.CSS_SELECTOR, ".actions button")])
        check("popup: the buttons stay on one line", d.execute_script(
            "const b = [...document.querySelectorAll('.actions button')].map((x) => x.getBoundingClientRect());"
            "return new Set(b.map((r) => Math.round(r.top))).size === 1 && b.every((r) => r.height < 44);"))
        fx.clear_clipboard()
        clips = fx.clips()
        before = len(sent_links(srv))
        fx.to_ext()
        button.click()
        prompt = wait(fx.prompt_text, 5) or ""
        check("the first time, Firefox asks whether Excerpt may open the obsidian link, and offers Always allow",
              "Allow the extension Excerpt: Markdown Web Clipper to open the obsidian link with Obsidian?" in prompt
              and "Always allow this extension to open obsidian links" in prompt, prompt[:200])
        check("nothing reaches Obsidian before the user allows it", len(sent_links(srv)) == before)
        same("the clip is already on the clipboard", fx.copied(), article)
        check("Open Link", fx.allow_prompt(always=True) == "Open Link")
        link = wait(lambda: sent_links(srv)[before:] and sent_links(srv)[-1], 5)
        check("Obsidian is asked for a new note named after the article, taking the text from the clipboard",
              link == f"obsidian://new?name={name}{tail}", link)
        check("the page stays where it was", fx.d.current_url == page_url, fx.d.current_url)
        fx.to_ext()
        check("popup: says it was sent, and what to check if nothing opened",
              "Sent" in d.find_element(By.ID, "obsidian").text and "Sent to Obsidian" in d.find_element(By.ID, "toast").text
              and d.find_element(By.ID, "obsidianNote").is_displayed()
              and "Nothing opened? Obsidian needs to be installed and started once" in d.find_element(By.ID, "obsidianNote").text)
        check("the clip is counted", wait(lambda: fx.clips() == clips + 1, 3), fx.clips())

        # ---- vault, folder, not opened; and what the user edited is what goes
        fx.settings(obsidianVault="My Notes", obsidianFolder="Web/Clippings", obsidianOpen=False)
        fx.popup()
        d.find_element(By.ID, "preview").send_keys(Keys.CONTROL, Keys.END)
        d.find_element(By.ID, "preview").send_keys("My own note.")
        fx.clear_clipboard()
        before = len(sent_links(srv))
        fx.to_ext()
        d.find_element(By.ID, "obsidian").click()
        link = wait(lambda: sent_links(srv)[before:] and sent_links(srv)[-1], 5)
        check("after Always allow, Firefox does not ask again", fx.prompt_text() is None)
        check("with a vault and a folder, and without opening the note",
              link == f"obsidian://new?file={encode('Web/Clippings/' + TITLE)}&vault={encode('My Notes')}&silent=true{tail}", link)
        same("the edited text is what goes", fx.copied(), article + "My own note.")

        # ---- the right-click menu and the shortcut, set to send to Obsidian
        fx.settings(quickAction="obsidian", obsidianVault="", obsidianFolder="", obsidianOpen=True)
        fx.open(srv.url("article.html"))
        fx.clear_clipboard()
        clips = fx.clips()
        before = len(sent_links(srv))
        fx.menu_click("#intro", MENU_PAGE)
        link = wait(lambda: sent_links(srv)[before:] and sent_links(srv)[-1], 6)
        check("menu: Clip page sends the article to Obsidian", link == f"obsidian://new?name={name}{tail}", link)
        same("menu: with the article on the clipboard", fx.copied(), article)
        check("menu: the page says it was sent", wait(lambda: fx.toast() == "✓ Sent to Obsidian", 4),
              (fx.toast() or "").encode("ascii", "replace").decode())
        check("menu: the clip is counted", wait(lambda: fx.clips() == clips + 1, 3))
        fx.select(SELECTIONS[3][1])
        fx.clear_clipboard()
        before = len(sent_links(srv))
        fx.shortcut()
        link = wait(lambda: sent_links(srv)[before:] and sent_links(srv)[-1], 6)
        check("shortcut: the selection goes to Obsidian, in a note named after the page", link == f"obsidian://new?name={name}{tail}", link)
        same("shortcut: with the selection on the clipboard", fx.copied(), SELECTIONS[3][2])
        fx.select("")

        # ---- the settings page
        fx.to_ext()
        d.get(f"{EXT}/options/options.html")
        wait(lambda: d.find_element(By.ID, "obsidianEg").text, 3)
        check("settings: the menu and shortcut can be set to Obsidian",
              d.find_element(By.CSS_SELECTOR, 'input[name="quickAction"][value="obsidian"]').is_selected())
        check("settings: an Obsidian card that says how it works and what Firefox asks the first time",
              "puts the clip on your clipboard" in d.find_element(By.ID, "obsidianCard").text
              and 'Tick "Always allow"' in d.find_element(By.ID, "obsidianCard").text)
        check("settings: without a vault or folder, Obsidian's own choices are used",
              d.find_element(By.ID, "obsidianEg").text == f'A clip of "{TITLE}" becomes the note {TITLE}.md in Obsidian\'s default location for '
                                                         "new notes, in the vault Obsidian has open.", d.find_element(By.ID, "obsidianEg").text)
        d.find_element(By.ID, "obsidianVault").send_keys("Research")
        d.find_element(By.ID, "obsidianFolder").send_keys("/../Web\\Clips: #1/")
        d.find_element(By.ID, "obsidianOpen").click()
        stored = wait(lambda: (lambda s: s if s.get("obsidianFolder") == "Web/Clips 1" and s.get("obsidianOpen") is False else None)(
            fx.store().get("settings") or {}), 4) or {}
        check("settings: vault, folder and 'open the note' are saved, the folder cleaned up",
              stored.get("obsidianVault") == "Research" and stored.get("obsidianFolder") == "Web/Clips 1", stored)
        fx.to_ext()
        d.find_element(By.ID, "obsidianVault").click()  # leave the folder box
        check("settings: the folder box shows what was kept once you leave it",
              wait(lambda: d.find_element(By.ID, "obsidianFolder").get_attribute("value") == "Web/Clips 1", 3),
              d.find_element(By.ID, "obsidianFolder").get_attribute("value"))
        check("settings: the example follows",
              d.find_element(By.ID, "obsidianEg").text == f'A clip of "{TITLE}" becomes the note {TITLE}.md in the folder Web/Clips 1, in the vault "Research".',
              d.find_element(By.ID, "obsidianEg").text)

        # ---- the address itself, for cases the browser does not show
        got = fx.api("""
          const S = ExcerptSettings;
          return {
            noClipboard: S.obsidianUrl("A b.md", {}, "Text & more #1"),
            folders: [" Clippings ", "a//b\\\\c", "..", "./x/.", "A[1]^b|c?", "x".repeat(300)].map(S.obsidianFolder),
            junk: S.normalize({ quickAction: "teleport", obsidianVault: 7, obsidianFolder: null, obsidianOpen: "no" }),
          };""")
        got = got if isinstance(got, dict) else {}
        check("without the clipboard the text itself goes in the address", got.get("noClipboard") == "obsidian://new?name=A%20b&content=Text%20%26%20more%20%231",
              got.get("noClipboard"))
        check("folders are cleaned: no empty, . or .. parts, no characters that break Obsidian links, 200 at most",
              (got.get("folders") or [])[:5] == ["Clippings", "a/b/c", "", "x", "A 1 b c"] and len((got.get("folders") or [""] * 6)[5]) == 200,
              got.get("folders"))
        junk = got.get("junk") or {}
        check("unknown values fall back to the defaults", junk.get("quickAction") == "copy" and junk.get("obsidianVault") == ""
              and junk.get("obsidianFolder") == "" and junk.get("obsidianOpen") is True, junk)

        # ---- nothing to send
        fx.open(srv.url("empty.html"))
        grant(fx)
        fx.popup()
        check("popup: nothing to clip, nothing to send", not d.find_element(By.ID, "obsidian").is_enabled())
    finally:
        fx.quit()


# What the popup and the settings page say on Firefox for Android in place of the desktop texts.
ANDROID_SELECTION_HINT = "To clip part of the page, long-press to select text, then open Excerpt again."
ANDROID_OBSIDIAN_NOTE = ("Handed to Obsidian, and the clip is on your clipboard. Nothing opened? Install the Obsidian app. "
                         "Firefox may ask to open it when you go back to the page.")
ANDROID_OBSIDIAN_ASK = ("The Obsidian app needs to be installed on this device. "
                        "Firefox may ask to open it when you go back to the page you clipped.")
ANDROID_FALLBACK = ("Excerpt put this clip on your clipboard, but Obsidian could not read it from there. "
                    "Paste it here: long-press and choose Paste.")

# Runs on a settings page in the second window (Fx.api). It loads an extension page in a frame and, as
# soon as the frame's document has its root element (the moment Firefox gives a page of the add-on its
# `browser`), makes browser.runtime.getPlatformInfo answer "android" and takes away the APIs Android
# lacks. The page's own module scripts run only once the whole page is parsed, which is later; the
# stand-in counts its calls in window.__android, so a check can tell that the page really asked it.
ANDROID_FRAME_JS = """
  const target = new URL(__PATH__, location.href).href;
  const drop = __DROP__;
  const frame = document.createElement('iframe');
  frame.id = 'androidFrame';
  frame.style.cssText = 'position: fixed; left: 0; top: 0; z-index: 9; border: 0; background: #fff;'
    + ' width: __WIDTH__px; height: __HEIGHT__px';
  document.body.append(frame);
  const seen = window.__android = { calls: 0, dropped: [], state: null };
  return await new Promise((resolve) => {
    const until = Date.now() + 8000;
    const tick = new MessageChannel();
    tick.port1.onmessage = () => {
      let w = null;
      try {
        w = frame.contentWindow;
        const doc = w.document;
        if (doc.URL !== target || !doc.documentElement || !('browser' in w)) w = null;
      } catch (e) {
        w = null;
      }
      if (w) {
        const api = w.browser;
        Object.defineProperty(api.runtime, 'getPlatformInfo', {
          configurable: true, writable: true,
          value: () => {
            seen.calls++;
            return w.Promise.resolve(w.JSON.parse('{"os": "android", "arch": "arm"}'));
          },
        });
        for (const name of drop) delete api[name];
        seen.dropped = drop.filter((name) => !(name in api));
        seen.state = w.document.readyState;
        resolve(seen);
      } else if (Date.now() > until) {
        seen.state = 'timed out';
        resolve(seen);
      } else {
        tick.port2.postMessage(0);
      }
    };
    frame.src = target;
    tick.port2.postMessage(0);
  });
"""


def android_frame(fx, path, width=412, height=780, drop=("menus", "commands")):
    """Open an extension page the way Firefox for Android runs it (ANDROID_FRAME_JS), in a frame of a fresh
    settings page in the second window. Returns what the stand-in found when it went in: the frame's
    readyState then ("loading") and the APIs it took away."""
    fx.to_ext()
    fx.d.get(f"{EXT}/options/options.html")
    code = (ANDROID_FRAME_JS.replace("__PATH__", json.dumps(path)).replace("__DROP__", json.dumps(list(drop)))
            .replace("__WIDTH__", str(width)).replace("__HEIGHT__", str(height)))
    got = fx.api(code)
    return got if isinstance(got, dict) else {"error": got}


def in_frame(fx, body):
    """Run JS on the page in android_frame's frame: `w` is its window, `doc` its document, `frame` the
    frame itself and `seen` what the stand-in noted."""
    return fx.api("const frame = document.getElementById('androidFrame'); const w = frame.contentWindow;"
                  " const doc = w.document; const seen = window.__android;" + body)


# The popup's layout in the frame: does anything stick out sideways, is the gear on screen, is any of the
# three buttons' labels cut off, and how tall is the preview.
PHONE_LAYOUT_JS = """
  const root = doc.documentElement;
  const gear = doc.getElementById('btnOptions').getBoundingClientRect();
  const cut = [...doc.querySelectorAll('.actions button')].filter((b) => {
    const r = doc.createRange();
    r.selectNodeContents(b);
    const text = r.getBoundingClientRect();
    const own = b.getBoundingClientRect();
    return text.left < own.left - 0.5 || text.right > own.right + 0.5;
  }).map((b) => b.textContent);
  return {
    width: frame.clientWidth, sideways: w.scrollMaxX, cut,
    gear: [gear.left, gear.right, gear.width, gear.height].map(Math.round),
    inside: gear.left >= 0 && gear.right <= root.clientWidth,
    preview: Math.round(doc.getElementById('preview').getBoundingClientRect().height),
  };"""


def session_android(unpacked, srv):
    """Firefox for Android, as far as desktop Firefox can show it: the settings page and the popup each run
    in a frame at phone size whose getPlatformInfo answers "android", without the right-click menu and the
    shortcuts, from before the page's own scripts start (ANDROID_FRAME_JS). Saving images next to the note
    is switched on with the downloads permission, as a desktop user may have it: Android must not use it."""
    fx = Fx(unpacked, hosts=[OTHER_HOST], prefs={"security.notification_enable_delay": 0})
    d = fx.d
    plain = expected("pictures.md")
    note = GALLERY + ".md"
    try:
        bss = json.loads((unpacked / "manifest.json").read_text(encoding="utf-8")).get("browser_specific_settings", {})
        check("manifest: for Firefox for Android 142 and later, as well as desktop",
              bss.get("gecko_android") == {"strict_min_version": "142.0"}
              and (bss.get("gecko") or {}).get("strict_min_version") == "142.0", bss)

        # ------------------------------------------------ set up: images next to the note, allowed for real
        fx.to_ext()
        wait(lambda: d.find_element(By.ID, "saveEg").text != "", 5)
        d.find_element(By.ID, "saveImages").click()
        wait(lambda: fx.permission_prompt(), 8)
        fx.answer_permission(True)
        check("set up: saving images is on, with the downloads permission",
              wait(lambda: fx.api("return (await ExcerptSettings.load()).saveImages === true"
                                  " && await browser.permissions.contains({permissions: ['downloads']});") is True, 5) is True)

        # ------------------------------------------------ the background: no downloads on Android
        gate = fx.api("""
          const bg = await browser.runtime.getBackgroundPage();
          const desktop = await bg.mayDownload();
          const real = bg.isAndroid;
          bg.isAndroid = () => Promise.resolve(true);
          try {
            return { desktop, android: await bg.mayDownload(),
                     save: await bg.saveNote({ fileName: 'Android.md', text: 'x', images: [] }) };
          } finally {
            bg.isAndroid = real;
          }""")
        gate = gate if isinstance(gate, dict) else {"error": gate}
        check("background: on Android it never uses Firefox's downloads, so the popup saves the plain way",
              gate.get("desktop") is True and gate.get("android") is False
              and gate.get("save") == {"ok": False, "error": "no-permission"} and tree(fx) == [], (gate, tree(fx)))

        # ------------------------------------------------ the settings page
        stub = android_frame(fx, "/options/options.html")
        wait(lambda: in_frame(fx, "const e = doc.getElementById('saveEg');"
                                  " return !!e && e.textContent !== '' && doc.getElementById('filesCard').hidden;") is True, 6)
        got = in_frame(fx, """
          const shown = (id) => w.getComputedStyle(doc.getElementById(id)).display !== 'none';
          return {
            calls: seen.calls, dropped: seen.dropped,
            files: shown('filesCard'), quick: shown('quickCard'), obsidian: shown('obsidianCard'),
            ask: doc.getElementById('obsidianAsk').textContent,
            fallback: w.ExcerptSettings.obsidianUrl('A b.md', {}, undefined, true),
          };""")
        got = got if isinstance(got, dict) else {"error": got}
        check("settings on Android: the stand-in was in place before the page's own scripts asked",
              (got.get("calls") or 0) >= 1 and got.get("dropped") == ["menus", "commands"], (stub, got.get("calls"), got.get("dropped")))
        check("settings on Android: no Saved files card, since Firefox for Android can not save the pictures",
              got.get("files") is False, got)
        check("settings on Android: no card for the right-click menu and the shortcut, which Android does not have",
              got.get("quick") is False, got)
        check("settings on Android: the Obsidian card says the app has to be installed",
              got.get("obsidian") is True and got.get("ask") == ANDROID_OBSIDIAN_ASK, got.get("ask"))
        check("on Android the note's fallback line says how to paste on a phone",
              got.get("fallback") == "obsidian://new?name=A%20b&clipboard&content=" + encode(ANDROID_FALLBACK), got.get("fallback"))

        # ------------------------------------------------ the popup, on a page with pictures
        fx.open(srv.url("pictures.html"))
        grant(fx)
        tab = fx.page_tab_id()
        stub = android_frame(fx, f"/popup/popup.html?tab={tab}")
        ready = wait(lambda: in_frame(fx, "const c = doc.getElementById('copy');"
                                          " return !!c && !c.disabled && doc.getElementById('linkText').textContent !== '';") is True, 10)
        got = in_frame(fx, """
          const shown = (id) => w.getComputedStyle(doc.getElementById(id)).display !== 'none';
          return {
            calls: seen.calls, dropped: seen.dropped,
            preview: doc.getElementById('preview').value,
            selectionOff: doc.querySelector('#mode [data-mode="selection"]').disabled,
            selectionHint: shown('selectionHint') ? doc.getElementById('selectionHint').textContent : null,
            shortcutHint: shown('hint'),
            note: doc.getElementById('obsidianNote').textContent,
          };""")
        got = got if isinstance(got, dict) else {"error": got}
        check("popup on Android: the stand-in was in place before the page's own scripts asked",
              ready is True and (got.get("calls") or 0) >= 1 and got.get("dropped") == ["menus", "commands"],
              (stub, ready, got.get("calls"), got.get("dropped")))
        same("popup on Android: the clip is the same as on desktop", got.get("preview"), plain)
        check("popup on Android: with nothing selected, a line says how to select on a touch screen",
              got.get("selectionOff") is True and got.get("selectionHint") == ANDROID_SELECTION_HINT, got.get("selectionHint"))
        check("popup on Android: no line about the right-click menu and the shortcut", got.get("shortcutHint") is False, got.get("shortcutHint"))
        check("popup on Android: the note shown after Send to Obsidian says to install the Obsidian app",
              got.get("note") == ANDROID_OBSIDIAN_NOTE, got.get("note"))

        # ---- the layout at phone widths (the desktop popup is 460px wide and keeps its own)
        wide = in_frame(fx, PHONE_LAYOUT_JS)
        wide = wide if isinstance(wide, dict) else {"error": wide}
        check("popup on a 412px phone: nothing sticks out sideways, the gear is on screen, the buttons show their whole labels",
              wide.get("width") == 412 and wide.get("sideways") == 0 and wide.get("inside") is True and wide.get("cut") == [], wide)
        check("popup on a phone: the gear is big enough for a finger", (wide.get("gear") or [0, 0, 0, 0])[2:] == [40, 40], wide.get("gear"))
        check("popup on a phone: the preview gets the room the screen has", (wide.get("preview") or 0) > 300, wide.get("preview"))
        in_frame(fx, "frame.style.width = '360px'; return frame.clientWidth;")
        time.sleep(0.3)
        narrow = in_frame(fx, PHONE_LAYOUT_JS)
        narrow = narrow if isinstance(narrow, dict) else {"error": narrow}
        check("popup on a 360px phone: nothing sticks out sideways either, and the labels are whole",
              narrow.get("width") == 360 and narrow.get("sideways") == 0 and narrow.get("inside") is True and narrow.get("cut") == [], narrow)
        in_frame(fx, "frame.style.width = '412px'; return frame.clientWidth;")
        time.sleep(0.3)

        # ---- Save: the plain way, with no "Saving..." and no claim that the file is saved already
        clear_downloads(fx)
        mark = len(srv.pictures)
        in_frame(fx, """
          const save = doc.getElementById('save');
          seen.labels = [];
          new w.MutationObserver(() => seen.labels.push(save.textContent))
            .observe(save, { childList: true, characterData: true, subtree: true });
          save.click();
          return true;""")
        same("popup on Android: Save writes the note alone, its pictures stay on the web", fx.saved(note, 10), plain)
        said = wait(lambda: in_frame(fx, "return doc.getElementById('toast').textContent;") == f"Firefox asks to download {note}", 4)
        after = in_frame(fx, "return { toast: doc.getElementById('toast').textContent, labels: seen.labels,"
                             " button: doc.getElementById('save').textContent };")
        after = after if isinstance(after, dict) else {"error": after}
        check("popup on Android: it says Firefox asks to download the file, and the button never says Saving or Saved",
              said is True and after.get("labels") == [] and after.get("button") == "Save .md file", after)
        check("popup on Android: no pictures folder, and Firefox's downloads fetched no picture",
              tree(fx) == [note] and not fetched(srv, mark), (tree(fx), fetched(srv, mark)))

        # ---- Send to Obsidian: the message is caught before the background would hand the address to
        # Firefox, and the clipboard is a stand-in that takes the text (a test click is not a user's)
        in_frame(fx, """
          seen.sent = [];
          const send = w.browser.runtime.sendMessage;
          w.browser.runtime.sendMessage = (msg) => {
            if (msg && msg.type === 'excerpt:obsidian') {
              seen.sent.push(msg.url);
              return w.Promise.resolve(w.JSON.parse('{"ok": true}'));
            }
            return send(msg);
          };
          Object.defineProperty(w.navigator, 'clipboard', { configurable: true, value: { writeText: () => w.Promise.resolve() } });
          doc.getElementById('obsidian').click();
          return true;""")
        sent = wait(lambda: (lambda s: s if isinstance(s, list) and s else None)(in_frame(fx, "return seen.sent;")), 5)
        shown = in_frame(fx, "const n = doc.getElementById('obsidianNote');"
                             " return w.getComputedStyle(n).display !== 'none' ? n.textContent : null;")
        check("popup on Android: Send to Obsidian puts the phone's fallback line in the address",
              sent == [f"obsidian://new?name={encode(GALLERY)}&clipboard&content={encode(ANDROID_FALLBACK)}"], sent)
        check("popup on Android: then shows the note about the Obsidian app", shown == ANDROID_OBSIDIAN_NOTE, shown)

        # ---- the same popup on desktop, for comparison
        fx.popup()
        check("the same popup on desktop: no Android line, and the desktop note",
              not d.find_element(By.ID, "selectionHint").is_displayed()
              and d.find_element(By.ID, "obsidianNote").get_attribute("textContent").startswith(
                  "Handed to Obsidian, and the clip is on your clipboard. Nothing opened? Obsidian needs to be installed"),
              d.find_element(By.ID, "obsidianNote").get_attribute("textContent"))
    finally:
        fx.quit()


SESSIONS = {"main": session_main, "ask": session_ask, "idle": session_idle, "obsidian": session_obsidian,
            "link": session_link, "images": session_images, "android": session_android}


def check_more_addons(api):
    """Rate pill and "More free add-ons" card on the settings page that is open now.
    The expected list comes from the shared file, so a new round only flips `live` flags."""
    more = wait(lambda: api("""
      const items = [...document.querySelectorAll('#moreAddons .more-item a')];
      if (!items.length) return null;
      const rate = document.querySelector('[data-rate]');
      const all = document.querySelector('[data-more-all]');
      const m = await import('/shared/more-addons.js');
      const me = browser.runtime.id;
      const self = m.ADDONS.find((a) => a.id === me);
      const fake = [{id: 'a', live: true, android: false}, {id: 'b', live: true, android: true},
                    {id: 'self', live: true, android: true}, {id: 'c', live: false, android: true}];
      return {
        names: items.map((a) => a.querySelector('.more-name').textContent),
        expected: m.ADDONS.filter((a) => a.live && a.id !== me).map((a) => a.name),
        left_out: m.ADDONS.filter((a) => !a.live || a.id === me).map((a) => a.name),
        self_slug: self ? self.slug : null, self_live: self ? self.live : null,
        hrefs: items.map((a) => a.href),
        newTab: items.every((a) => a.target === '_blank' && a.rel === 'noopener'),
        rate: rate.hidden ? null : rate.href, rateNewTab: rate.target === '_blank',
        all: all.href,
        androidPick: m.moreAddons('self', 'android', fake).map((x) => x.id),
        desktopPick: m.moreAddons('self', 'win', fake).map((x) => x.id),
      };
    """))
    more = more if isinstance(more, dict) else {}
    check("this add-on is marked live in the shared add-on list", more.get("self_live") is True, more.get("self_slug"))
    check("settings page lists every other live add-on, in order",
          bool(more.get("names")) and more.get("names") == more.get("expected"), (more.get("names"), more.get("expected")))
    check("it leaves out itself and add-ons still in review",
          bool(more.get("names")) and not set(more["names"]) & set(more.get("left_out") or []), more.get("left_out"))
    check("each listed add-on links to its AMO page in a new tab",
          bool(more.get("hrefs")) and all(h.startswith("https://addons.mozilla.org/firefox/addon/") for h in more["hrefs"])
          and more.get("newTab") is True, more.get("hrefs"))
    check("rate link opens this add-on's own AMO page",
          bool(more.get("self_slug")) and more.get("rate") == "https://addons.mozilla.org/firefox/addon/%s/" % more.get("self_slug")
          and more.get("rateNewTab") is True, more.get("rate"))
    check("see-all link opens the author's AMO page",
          more.get("all") == "https://addons.mozilla.org/firefox/user/20013808/", more.get("all"))
    check("list skips itself and unreleased add-ons, and desktop-only ones on Android",
          more.get("desktopPick") == ["a", "b"] and more.get("androidPick") == ["b"],
          (more.get("desktopPick"), more.get("androidPick")))


def check_milestone_card(api):
    """The shared thank-you card, driven directly on the extension page that is open now:
    the first card a user ever gets asks for a rating, later ones for a tip. Leaves storage as it found it."""
    out = api("""
      const m = await import('/shared/support.js');
      const lists = await import('/shared/more-addons.js');
      const self = lists.ADDONS.find((a) => a.id === browser.runtime.id);
      const KEY = 'supportNudge';
      const saved = (await browser.storage.local.get(KEY))[KEY];
      const box = document.createElement('div');
      document.body.append(box);
      box.addEventListener('click', (e) => e.preventDefault(), true);  // a test click must not open AMO or Ko-fi
      const fact = (n) => `Fact ${n}.`;
      const stored = async () => (await browser.storage.local.get(KEY))[KEY];
      const settle = async (pred) => {
        for (let i = 0; i < 60; i++) {
          const s = await stored();
          if (s && pred(s)) return s;
          await new Promise((r) => setTimeout(r, 50));
        }
        return (await stored()) || null;
      };
      const snap = () => {
        const rate = box.querySelector('a[data-rate-ask]');
        const tip = box.querySelector('a[data-support]');
        return {
          text: box.querySelector('p') ? box.querySelector('p').textContent : '',
          rate: rate ? rate.href : null, rateLabel: rate ? rate.textContent.trim() : null,
          rateNewTab: rate ? rate.target === '_blank' && rate.rel === 'noopener' : null,
          tip: tip ? tip.href : null,
          buttons: [...box.querySelectorAll('button')].map((b) => b.textContent),
        };
      };
      const out = { slug: self ? self.slug : null, name: self ? self.name : null };
      try {
        await browser.storage.local.remove(KEY);
        out.early = await m.maybeShowMilestone(box, 4, [5, 50], fact);
        out.shown1 = await m.maybeShowMilestone(box, 5, [5, 50], fact);
        out.first = snap();
        box.querySelectorAll('button')[0].click();  // Not now
        out.after1 = await settle((s) => (s.seen || []).includes(5));
        out.hidden1 = box.hidden;
        out.again = await m.maybeShowMilestone(box, 5, [5, 50], fact);
        out.shown2 = await m.maybeShowMilestone(box, 50, [5, 50], fact);
        out.second = snap();
        box.querySelectorAll('button')[1].click();  // Don't ask again
        out.after2 = await settle((s) => s.optOut === true);
        out.afterOptOut = await m.maybeShowMilestone(box, 500, [5, 50, 500], fact);
        // Someone who saw a tip card under an older version: no rating ask recorded yet.
        await browser.storage.local.set({ [KEY]: { seen: [5], optOut: false } });
        out.shown3 = await m.maybeShowMilestone(box, 50, [5, 50], fact);
        out.third = snap();
        const link = box.querySelector('a[data-rate-ask]');
        if (link) link.click();
        out.after3 = await settle((s) => s.rateAsked === true && (s.seen || []).includes(50));
      } finally {
        if (saved === undefined) await browser.storage.local.remove(KEY);
        else await browser.storage.local.set({ [KEY]: saved });
        box.remove();
      }
      return out;
    """)
    out = out if isinstance(out, dict) else {"error": out}
    amo = "https://addons.mozilla.org/firefox/addon/%s/" % out.get("slug")
    first, second, third = (out.get(k) or {} for k in ("first", "second", "third"))
    check("thank-you card: nothing before the first milestone", out.get("early") is False, out.get("error") or out.get("early"))
    check("thank-you card: the first one a user ever gets asks for a rating, not a tip",
          out.get("shown1") is True and bool(out.get("slug")) and first.get("rate") == amo and first.get("rateNewTab") is True
          and first.get("tip") is None and first.get("rateLabel") == "\u2605 Rate %s" % out.get("name")
          and first.get("text") == "Fact 5. It's free, with no ads and no tracking. If it's useful to you, a rating on Firefox Add-ons helps other people find it."
          and first.get("buttons") == ["Not now", "Don't ask again"], first)
    check("thank-you card: 'Not now' closes it and that milestone never comes back",
          out.get("hidden1") is True and 5 in ((out.get("after1") or {}).get("seen") or [])
          and (out.get("after1") or {}).get("rateAsked") is True and out.get("again") is False, (out.get("after1"), out.get("again")))
    check("thank-you card: the next milestone asks for a tip on Ko-fi",
          out.get("shown2") is True and second.get("tip") == "https://ko-fi.com/carcer7378" and second.get("rate") is None
          and second.get("text") == "Fact 50. It's free, with no ads and no tracking. If that's worth a coffee, tips keep it maintained.", second)
    check("thank-you card: 'Don't ask again' is final",
          (out.get("after2") or {}).get("optOut") is True and out.get("afterOptOut") is False, (out.get("after2"), out.get("afterOptOut")))
    check("thank-you card: someone who saw a tip card under an older version is asked to rate once",
          out.get("shown3") is True and third.get("rate") == amo and third.get("tip") is None
          and (out.get("after3") or {}).get("rateAsked") is True and 50 in ((out.get("after3") or {}).get("seen") or []), (third, out.get("after3")))


def main():
    os.environ.setdefault("SE_AVOID_STATS", "true")  # Selenium Manager: no usage ping
    names = [a for a in sys.argv[1:] if a in SESSIONS] or list(SESSIONS)
    unpacked = unpack_build()
    srv = Server(PORT)
    try:
        for name in names:
            print(f"--- {name}", flush=True)
            try:
                SESSIONS[name](unpacked, srv)
            except Exception as e:  # noqa: BLE001
                check(f"{name}: session ran to the end", False, repr(e)[:300])
    finally:
        srv.stop()
        shutil.rmtree(unpacked, ignore_errors=True)
        failed = [n for n, ok in results if not ok]
        print(f"\n{len(results) - len(failed)}/{len(results)} passed")
        if failed:
            print("FAILED: " + ", ".join(failed))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    assert ADDON_ID
    main()
