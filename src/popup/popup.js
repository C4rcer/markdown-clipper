import { wireSupportLinks, maybeShowMilestone } from "../shared/support.js";

const Settings = globalThis.ExcerptSettings;
const Link = globalThis.ExcerptLink;
const $ = (id) => document.getElementById(id);

// ?tab=<id> drives the popup from a normal tab (the E2E and the listing screenshots).
const params = new URLSearchParams(location.search);
const forcedTab = params.has("tab") ? Number(params.get("tab")) : null;

// Firefox for Android opens Excerpt from Firefox's menu, Extensions, Excerpt. It has no downloads for
// add-ons, Obsidian there is an app, and a finger gets no tooltips. Asked once, before the first clip:
// desktop Firefox answers win, mac, linux or openbsd.
const platform = browser.runtime.getPlatformInfo().then((info) => info.os === "android", () => false);
let android = false;
const ANDROID_OBSIDIAN_NOTE = "Handed to Obsidian, and the clip is on your clipboard. Nothing opened? Install the Obsidian app. "
  + "Firefox may ask to open it when you go back to the page.";

const MODES = ["article", "page", "selection"];
let tabId = forcedTab;
let mode = "auto"; // what the preview shows; "auto" until the first clip comes back
let fileName = "";
let images = []; // addresses of the pictures in the clip, for saving them next to the note
let pageUrl = "";
let linkMarkdown = ""; // the page as a Markdown link
let saving = false;
let ready = false; // there is Markdown in the preview
let asking = 0; // newest request wins when the user switches quickly
let toastTimer = 0;

const countWords = (text) => (text.trim().match(/\S+/g) || []).length;

function toast(message, bad) {
  const t = $("toast");
  t.textContent = message;
  t.classList.toggle("bad", !!bad);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 1800);
}

function showCount() {
  const text = $("preview").value;
  const words = countWords(text);
  $("count").textContent = ready
    ? (words === 1 ? "1 word" : words.toLocaleString("en-US") + " words") + " \u00B7 " + text.length.toLocaleString("en-US") + " characters"
    : "";
}

function render(hasSelection) {
  for (const b of $("mode").children) {
    const on = b.dataset.mode === mode;
    b.setAttribute("aria-checked", String(on));
    b.tabIndex = on || (mode === "auto" && b.dataset.mode === "article") ? 0 : -1;
    if (b.dataset.mode === "selection" && hasSelection !== undefined) {
      b.disabled = !hasSelection;
      b.title = hasSelection ? "Only the text you selected on the page" : "Select some text on the page first";
    }
  }
  // A finger gets no tooltip: on Android a line says how to clip part of the page.
  $("selectionHint").hidden = !android || !$("mode").querySelector('[data-mode="selection"]').disabled || !$("error").hidden;
  $("preview").readOnly = !ready;
  $("copy").disabled = !ready;
  $("save").disabled = !ready || saving;
  $("obsidian").disabled = !ready;
  $("file").textContent = ready ? fileName : "";
  showCount();
}

function fail(error, hasSelection) {
  ready = false;
  $("preview").value = "";
  $("note").hidden = true;
  const messages = {
    blocked: "Firefox doesn't let add-ons read this page. Open a regular website and try again.",
    unsupported: "Excerpt can't clip this kind of document. It works on regular web pages.",
    empty: "There is nothing to clip here.",
    "no-selection": "Nothing is selected on the page. Select some text first, or clip the article.",
  };
  $("error").textContent = messages[error] || "This page could not be clipped. Reload it and try again.";
  $("error").hidden = false;
  render(hasSelection);
}

async function clip(want) {
  const mine = ++asking;
  $("error").hidden = true;
  $("obsidianNote").hidden = true;
  let result;
  try {
    if (tabId == null) {
      const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
      tabId = tab ? tab.id : null;
    }
    result = await browser.runtime.sendMessage({ type: "excerpt:clip", tabId, mode: want });
  } catch {
    result = { ok: false, error: "failed" };
  }
  if (mine !== asking) return;
  if (!result || !result.ok) {
    if (result && MODES.includes(result.mode)) mode = result.mode;
    else if (MODES.includes(want)) mode = want;
    fail(result && result.error, result ? result.hasSelection : undefined);
    return;
  }
  mode = result.mode;
  fileName = result.fileName;
  images = Array.isArray(result.images) ? result.images : [];
  pageUrl = result.url || "";
  ready = true;
  $("preview").value = result.text;
  $("preview").scrollTop = 0;
  $("note").textContent = "Nothing here reads like an article, so this is the whole page.";
  $("note").hidden = !result.fallback;
  render(result.hasSelection);
}

// ------------------------------------------------------------------- actions

function flash(button, label) {
  const old = button.dataset.label || button.textContent;
  button.dataset.label = old;
  button.textContent = label;
  clearTimeout(Number(button.dataset.timer));
  button.dataset.timer = String(setTimeout(() => { button.textContent = old; }, 1400));
}

function done() {
  browser.runtime.sendMessage({ type: "excerpt:done" }).catch(() => {});
}

async function copy() {
  const text = $("preview").value;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    toast("Could not copy", true);
    return;
  }
  flash($("copy"), "\u2713 Copied");
  toast("\u2713 Copied as Markdown");
  done();
}

function savePlain(text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  if (android) {
    // Firefox for Android asks first, over the popup: nothing is saved yet.
    toast("Firefox asks to download " + fileName);
  } else {
    flash($("save"), "✓ Saved");
    toast("✓ Saved " + fileName);
  }
  done();
}

/**
 * Save the preview as a .md file. With "Save a clip's images next to the note"
 * on (settings), the background does it through Firefox's downloads: the
 * pictures the text still shows go into a folder next to the note. That takes
 * a moment, and it goes on when the popup is closed meanwhile.
 */
async function save() {
  if (saving) return;
  const text = $("preview").value;
  let withImages = false;
  try {
    // Never on Android: an add-on's download gets no answer there (mayDownload in background.js).
    withImages = !android && (await Settings.load()).saveImages && await browser.permissions.contains({ permissions: ["downloads"] });
  } catch {
    withImages = false;
  }
  if (!withImages) {
    savePlain(text);
    return;
  }
  saving = true;
  const label = $("save").dataset.label || $("save").textContent;
  $("save").dataset.label = label;
  clearTimeout(Number($("save").dataset.timer));
  $("save").textContent = "Saving...";
  $("save").disabled = true;
  let res = null;
  try {
    res = await browser.runtime.sendMessage({ type: "excerpt:save", tabId, fileName, text, images, pageUrl });
  } catch {
    res = null;
  }
  saving = false;
  $("save").textContent = label;
  $("save").disabled = !ready;
  if (res && res.ok) {
    flash($("save"), "✓ Saved");
    toast("✓ " + res.message);
    done();
  } else if (res && res.error === "no-permission") {
    savePlain(text); // the permission was taken back a moment ago: the note alone, the usual way
  } else {
    toast("Could not save the file", true);
  }
}

/** The page as a Markdown link, under the buttons. The background knows the title a clip would carry. */
async function showLink() {
  let res = null;
  try {
    res = await browser.runtime.sendMessage({ type: "excerpt:link", tabId });
  } catch {
    res = null;
  }
  linkMarkdown = res && res.ok ? Link.markdown(res.title, res.url) : "";
  $("linkText").textContent = linkMarkdown;
  $("linkText").title = linkMarkdown;
  $("copyLink").disabled = !linkMarkdown;
  $("linkRow").hidden = !linkMarkdown;
}

async function copyLink() {
  if (!linkMarkdown) return;
  try {
    await navigator.clipboard.writeText(linkMarkdown);
  } catch {
    toast("Could not copy", true);
    return;
  }
  flash($("copyLink"), "✓ Copied");
  toast("✓ Copied page link as Markdown");
}

/**
 * A new note in Obsidian: the clip goes on the clipboard and the background
 * hands Firefox an obsidian:// address that tells Obsidian to take it from
 * there (ExcerptSettings.obsidianUrl). Firefox can not say whether Obsidian
 * opened, so the popup says what it did, not that a note exists.
 */
async function sendToObsidian() {
  const text = $("preview").value;
  let onClipboard = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    onClipboard = false; // then the text goes in the address itself
  }
  const settings = await Settings.load();
  const url = Settings.obsidianUrl(fileName, settings, onClipboard ? undefined : text, android);
  let res = null;
  try {
    res = await browser.runtime.sendMessage({ type: "excerpt:obsidian", tabId, url });
  } catch {
    res = null;
  }
  if (!res || !res.ok) {
    toast("Could not open Obsidian", true);
    return;
  }
  flash($("obsidian"), "✓ Sent");
  toast("✓ Sent to Obsidian");
  $("obsidianNote").hidden = false;
  done();
}

// -------------------------------------------------------------------- wiring

wireSupportLinks();

$("btnOptions").addEventListener("click", () => {
  browser.runtime.openOptionsPage();
  if (forcedTab == null) window.close();
});

$("mode").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-mode]");
  if (b && !b.disabled && b.dataset.mode !== mode) clip(b.dataset.mode);
});
$("mode").addEventListener("keydown", (e) => {
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const usable = Array.from($("mode").children).filter((b) => !b.disabled);
  const at = usable.findIndex((b) => b.dataset.mode === mode);
  const next = usable[(Math.max(at, 0) + step + usable.length) % usable.length];
  next.focus();
  next.click();
});

$("frontMatter").addEventListener("change", async (e) => {
  await Settings.save({ frontMatter: e.target.checked });
  clip(mode);
});

$("preview").addEventListener("input", showCount);
$("copy").addEventListener("click", copy);
$("save").addEventListener("click", save);
$("obsidian").addEventListener("click", sendToObsidian);
$("copyLink").addEventListener("click", copyLink);

if (browser.commands) {
  browser.commands.getAll().then((all) => {
    const cmd = all.find((c) => c.name === "clip");
    if (cmd && cmd.shortcut) {
      $("shortcut").textContent = cmd.shortcut;
      $("hint").hidden = false;
    }
    const link = all.find((c) => c.name === "copy-link");
    // The link has a shortcut of its own; the button's tooltip names it.
    if (link && link.shortcut) $("copyLink").title = `Copy a link to this page as Markdown (${link.shortcut} does it without the popup)`;
  }, () => {});
}

(async () => {
  const settings = await Settings.load();
  android = await platform;
  // Firefox for Android shows the popup full screen: it may fill the width there (popup.css).
  document.documentElement.classList.toggle("android", android);
  if (android) $("obsidianNote").textContent = ANDROID_OBSIDIAN_NOTE;
  $("frontMatter").checked = settings.frontMatter;
  render();
  await clip("auto");
  if (ready) $("copy").focus(); // open the popup, press Enter: copied
  showLink();
  let clips = 0;
  try {
    const got = await browser.storage.local.get({ stats: { clips: 0 } });
    clips = (got.stats && got.stats.clips) || 0;
  } catch {
    clips = 0;
  }
  maybeShowMilestone($("supportCard"), clips, [25, 250], (m) =>
    `You've clipped ${m} pages with Excerpt.`);
})();
