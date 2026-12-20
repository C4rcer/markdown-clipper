// Event page. It clips a tab on request (popup, right-click menu, shortcut)
// and, for the menu and the shortcut, copies or saves the result. It also
// copies Markdown links, and saves a note together with its pictures.
//
// The only access to pages is activeTab: Firefox grants it for the tab the
// user opened the popup on, right-clicked in, or pressed the shortcut on.
"use strict";

const Settings = globalThis.ExcerptSettings;
const Link = globalThis.ExcerptLink;
const FILES = ["vendor/Readability.js", "vendor/turndown.js", "content/markdown.js", "content/clip.js"];

/** Call one function of content/clip.js in a frame of a tab. */
async function call(tabId, frameId, method, ...args) {
  const results = await browser.scripting.executeScript({
    target: { tabId, frameIds: [frameId] },
    func: (name, list) => globalThis.__excerpt[name](...list),
    args: [method, args],
  });
  const first = results && results[0];
  if (!first || first.error) throw new Error(String((first && first.error && (first.error.message || first.error)) || "no result"));
  return first.result;
}

/** Put the clipper into a frame of a tab. Never throws: { ok: true }, or { ok: false, error }. */
async function inject(tabId, frameId) {
  // about: pages, addons.mozilla.org, the PDF viewer, reader view: Firefox lets
  // no add-on in there, with or without activeTab. Depending on the page it
  // either refuses outright or answers with an empty result.
  try {
    const injected = await browser.scripting.executeScript({ target: { tabId, frameIds: [frameId] }, files: FILES });
    if (!injected || !injected[0]) return { ok: false, error: "blocked" };
    if (injected[0].error) return { ok: false, error: "failed", detail: String(injected[0].error.message || injected[0].error) };
    return { ok: true };
  } catch (e) {
    return { ok: false, error: "blocked", detail: String((e && e.message) || e) };
  }
}

/** Inject the clipper into a frame and clip. Never throws: failures come back as { ok: false, error }. */
async function clipTab(tabId, frameId, request) {
  const there = await inject(tabId, frameId);
  if (!there.ok) return there;
  try {
    const result = await call(tabId, frameId, "clip", request);
    return result ? { ...result, frameId } : { ok: false, error: "failed" };
  } catch (e) {
    return { ok: false, error: "failed", detail: String((e && e.message) || e) };
  }
}

// ------------------------------------------------------------------ counters

// One at a time, so two quick clips can not lose a count.
let counting = Promise.resolve();

function countClip() {
  counting = counting.then(async () => {
    const got = await browser.storage.local.get({ stats: { clips: 0 } });
    await browser.storage.local.set({ stats: { clips: ((got.stats && got.stats.clips) || 0) + 1 } });
  }).catch(() => {});
  return counting.then(() => ({ ok: true }));
}

// ------------------------------------------------- right-click menu, shortcut

let flagTimer = 0;

/**
 * Nothing can be shown inside this page: say it on the toolbar button instead.
 * Red with "!" for something that did not work, green with a check mark for
 * something that did (a link copied on a page Excerpt may not enter).
 */
async function flag(title, ok) {
  try {
    await browser.action.setBadgeBackgroundColor({ color: ok ? "#0B7A3E" : "#B3261E" });
    await browser.action.setBadgeText({ text: ok ? "✓" : "!" });
    await browser.action.setTitle({ title });
    clearTimeout(flagTimer);
    flagTimer = setTimeout(() => {
      browser.action.setBadgeText({ text: "" });
      browser.action.setTitle({ title: null });
    }, 2500);
  } catch {
    // The badge is a nicety only.
  }
}

async function say(tabId, frameId, message, ok) {
  try {
    await call(tabId, frameId, "toast", message, ok);
  } catch {
    if (!ok) flag("Excerpt: " + message);
  }
}

/** Save through a link in this (invisible) page. Only for pages that can not start a download themselves. */
function saveHere(fileName, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

/**
 * Hand an obsidian:// address to Firefox in the tab the clip came from, as the
 * official Obsidian Web Clipper does. The page stays where it is: Firefox passes
 * the address to the app registered for it. The first time Firefox asks whether
 * Excerpt may open obsidian links ("Always allow" is offered). With no Obsidian
 * installed nothing happens at all, so the messages never claim a note was made.
 */
function openObsidian(tabId, url) {
  return browser.tabs.update(tabId, { url });
}

// ------------------------------------------ a saved note with its pictures
//
// Off unless the user turns it on in the settings, which is also where Firefox
// asks for the "downloads" permission. Each picture the note shows is fetched
// by Firefox's own download manager (the only way an add-on without access to
// websites can get a picture from another site) into a folder next to the
// note, and the note is written last, pointing at the pictures that arrived.

const IMAGE_EXT = /\.(png|jpe?g|gif|webp|avif|svg|bmp|ico|apng|tiff?|jxl)$/i;
const IMAGE_TYPES = {
  "image/png": "png", "image/apng": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp", "image/avif": "avif",
  "image/svg+xml": "svg", "image/bmp": "bmp", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico", "image/tiff": "tif",
  "image/jxl": "jxl",
};
const GUESS = "jpg"; // for a picture whose address does not say what it is, until Firefox reports its type
const MAX_IMAGES = 200; // per note; the rest keep their web address
const IMAGES_AT_ONCE = 6;
const IMAGES_TIME = 15000; // ms for all the pictures of one note; what has not arrived by then keeps its web address
const NOTE_TIME = 10000;

// Firefox for Android? Asked once, when first needed. Desktop Firefox answers win, mac, linux or openbsd.
let androidAnswer = null;

function isAndroid() {
  if (!androidAnswer) androidAnswer = browser.runtime.getPlatformInfo().then((info) => info.os === "android", () => false);
  return androidAnswer;
}

/**
 * May Excerpt download files? The user allows that on the settings page and can take it back in Firefox.
 * Never on Firefox for Android: an add-on's download never gets an answer there, so a note would never
 * be saved. When it says no, Save writes the note alone, the usual way.
 */
async function mayDownload() {
  try {
    if (await isAndroid()) return false;
    return !!browser.downloads && await browser.permissions.contains({ permissions: ["downloads"] });
  } catch {
    return false;
  }
}

/**
 * A name Firefox's downloads take as it is. They refuse any name their own
 * clean-up would change (measured in Firefox 147): " % * / : < > ? \ |,
 * control and invisible characters, odd spaces, dots or spaces at either end,
 * and the device names Windows reserves.
 */
function safeName(name) {
  let s = String(name == null ? "" : name).normalize("NFC")
    .replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}"%*/:<>?\\|]+/gu, " ")
    .replace(/\s+/gu, " ")
    .replace(/^[. ]+|[. ]+$/g, "");
  if (/^(con|prn|aux|nul|com\d|lpt\d)(\.|$)/i.test(s)) s = "_" + s;
  return s;
}

/**
 * Every picture in Markdown text, "![words](address)", through fn(address):
 * what it returns takes the address's place, null leaves it. Code blocks and
 * code spans are skipped: a picture written out as an example stays as it is.
 */
function mapImages(text, fn) {
  let fence = null;
  return String(text).split("\n").map((line) => {
    const mark = /^\s*(`{3,}|~{3,})/.exec(line);
    if (fence) {
      if (mark && mark[1][0] === fence[0] && mark[1].length >= fence.length && line.trim() === mark[1]) fence = null;
      return line;
    }
    if (mark) {
      fence = mark[1];
      return line;
    }
    return line.replace(/(`+)[^`]*?\1(?!`)|(!\[(?:\\.|[^\]\\])*\]\()([^()\s]+)(\))/g, (all, code, open, address, close) => {
      if (code) return all;
      const to = fn(address);
      return to == null ? all : open + to + close;
    });
  }).join("\n");
}

/** A file name for a picture, from its address. `ext` is "" when the address does not say what kind of picture it is. */
function imageName(src) {
  let last = "";
  try {
    const path = new URL(src).pathname;
    last = path.slice(path.lastIndexOf("/") + 1);
    try {
      last = decodeURIComponent(last);
    } catch {
      // Not valid percent-encoding: use it as it stands.
    }
  } catch {
    last = "";
  }
  const found = IMAGE_EXT.exec(last);
  const ext = found ? found[0].toLowerCase() : "";
  let stem = (found ? last.slice(0, -found[0].length) : last).normalize("NFC")
    .replace(/[^\p{L}\p{N}\p{M} ._()-]+/gu, "-").replace(/\s+/g, " ").replace(/-{2,}/g, "-").replace(/^[-. ]+|[-. ]+$/g, "");
  stem = Array.from(stem).slice(0, 60).join("").replace(/[-. ]+$/, "");
  stem = safeName(stem);
  return { stem: stem || "image", ext };
}

/** What a download's reported type says: is it (possibly) a picture, and which file ending goes with it. */
function kindOf(mime) {
  const type = String(mime || "").toLowerCase().split(";")[0].trim();
  if (!type) return { ok: true, ext: "" }; // not known yet, or never told
  if (type.startsWith("image/")) return { ok: true, ext: IMAGE_TYPES[type] || "" };
  // A web page or an error message in place of the picture (a login wall, "hotlinking is not allowed").
  if (type.startsWith("text/") || /(json|xml|html|pdf|javascript)/.test(type)) return { ok: false, ext: "" };
  return { ok: true, ext: "" }; // application/octet-stream and the like: Firefox was not told, the file may well be fine
}

/**
 * What a browser would send as the Referer when the page itself loads the
 * picture: the page for a picture of the same site, only the site for a picture
 * from elsewhere, nothing from https to http. Some sites refuse to serve their
 * pictures without it.
 */
function refererFor(pageUrl, src) {
  try {
    const page = new URL(pageUrl);
    const image = new URL(src);
    if (!/^https?:$/.test(page.protocol)) return null;
    if (page.protocol === "https:" && image.protocol !== "https:") return null;
    return page.origin === image.origin ? page.origin + page.pathname + page.search : page.origin + "/";
  } catch {
    return null;
  }
}

/** Wait until a download is no longer running, the time is up, or stop(item) says it has seen enough. */
async function settled(id, deadline, stop) {
  for (;;) {
    let item = null;
    try {
      [item] = await browser.downloads.search({ id });
    } catch {
      item = null;
    }
    if (!item) return null;
    if (item.state !== "in_progress" || Date.now() >= deadline || (stop && stop(item))) return item;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
}

/** Take a download back: stop it, delete what it wrote, and drop it from Firefox's list of downloads. */
async function discard(id) {
  try {
    await browser.downloads.cancel(id);
  } catch {
    // Already finished or already gone.
  }
  try {
    const [now] = await browser.downloads.search({ id });
    if (now && now.state === "complete") await browser.downloads.removeFile(id);
  } catch {
    // Nothing on disk.
  }
  try {
    await browser.downloads.erase({ id });
  } catch {
    // Not in the list.
  }
}

/**
 * One picture into the note's folder. Resolves with the full path Firefox gave
 * the file, or null when the picture did not arrive (then nothing of it is left
 * on disk or in the list of downloads).
 */
async function fetchImage(src, dir, name, job) {
  const referer = refererFor(job.pageUrl, src);
  let ending = name.ext || "." + GUESS;
  let stem = name.stem;
  for (let attempt = 0; attempt < 2 && Date.now() < job.deadline; attempt++) {
    const options = { url: src, filename: dir + "/" + stem + ending, saveAs: false, conflictAction: "uniquify" };
    if (referer) options.headers = [{ name: "Referer", value: referer }];
    if (job.incognito) options.incognito = true;
    let id;
    try {
      id = await browser.downloads.download(options);
    } catch (e) {
      // A name Firefox will not take after all: once more under a plain one.
      if (stem !== "image" && /illegal|filename/i.test(String((e && e.message) || e))) {
        stem = "image";
        attempt--;
        continue;
      }
      return null;
    }
    // Firefox never adds a file ending by itself. When the address had none, the guess is checked against the
    // type Firefox reports as soon as the server has answered, and a wrong guess is fetched again under the right name.
    const first = attempt === 0;
    const wrong = (item) => {
      const kind = kindOf(item.mime);
      return !kind.ok || (first && !name.ext && !!kind.ext && kind.ext !== GUESS);
    };
    const item = await settled(id, job.deadline, wrong);
    if (!item) return null;
    const kind = kindOf(item.mime);
    if (kind.ok && !wrong(item) && item.state === "complete") {
      browser.downloads.erase({ id }).catch(() => {}); // the list of downloads shows the note, not each of its pictures
      return item.filename;
    }
    await discard(id);
    if (!kind.ok || !wrong(item)) return null; // not a picture, failed, or out of time
    ending = "." + kind.ext;
  }
  return null;
}

/**
 * Save a note through Firefox's downloads, with the pictures its text shows in
 * a folder next to it ("Title.md" and "Title.assets"). The text is the one the
 * user sees (they may have edited it): only pictures still in it are fetched.
 * Never throws. { ok, name, images, wanted } or { ok: false, error }.
 */
async function saveNote(job) {
  if (!(await mayDownload())) return { ok: false, error: "no-permission" };
  const settings = await Settings.load();
  const folder = settings.saveFolder.split("/").map(safeName).filter(Boolean).join("/");
  const prefix = folder ? folder + "/" : "";
  const stem = safeName(String(job.fileName || "").replace(/\.md$/i, "")) || "clip";
  let text = String(job.text == null ? "" : job.text);

  // The pictures the text shows, in the order the page had them, each once.
  const shown = new Set();
  mapImages(text, (address) => {
    shown.add(address);
    return null;
  });
  const wanted = [];
  for (const src of Array.isArray(job.images) ? job.images : []) {
    if (typeof src !== "string" || !/^https?:\/\//i.test(src)) continue;
    if (shown.has(Link.destination(src)) && !wanted.includes(src)) wanted.push(src);
  }

  const places = new Map(); // address as the text has it -> the file next to the note
  const todo = wanted.slice(0, MAX_IMAGES);
  const run = { pageUrl: job.pageUrl, incognito: !!job.incognito, deadline: Date.now() + IMAGES_TIME };
  const taken = new Set();
  let next = 0;
  const worker = async () => {
    while (next < todo.length && Date.now() < run.deadline) {
      const src = todo[next++];
      const name = imageName(src);
      let unique = name.stem;
      for (let n = 2; taken.has(unique.toLowerCase()); n++) unique = name.stem + "-" + n;
      taken.add(unique.toLowerCase());
      let path = null;
      try {
        path = await fetchImage(src, prefix + stem + ".assets", { stem: unique, ext: name.ext }, run);
      } catch {
        path = null;
      }
      // Where the file really is: Firefox may have numbered it, "photo(1).jpg", when the name was taken.
      if (path) places.set(Link.destination(src), Link.relativePath(path.split(/[\\/]/).slice(-2)));
    }
  };
  await Promise.all(Array.from({ length: Math.min(IMAGES_AT_ONCE, todo.length) }, worker));
  if (places.size) text = mapImages(text, (address) => (places.has(address) ? places.get(address) : null));

  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  try {
    let id = null;
    // The folder and the name are cleaned up above; should Firefox refuse them anyway, the note is still saved.
    for (const target of [prefix + stem + ".md", stem + ".md", "clip.md"]) {
      try {
        const options = { url, filename: target, saveAs: false, conflictAction: "uniquify" };
        if (job.incognito) options.incognito = true;
        id = await browser.downloads.download(options);
        break;
      } catch {
        id = null;
      }
    }
    if (id == null) return { ok: false, error: "failed" };
    const item = await settled(id, Date.now() + NOTE_TIME, null);
    if (!item || item.state !== "complete") return { ok: false, error: "failed" };
    return { ok: true, name: item.filename.split(/[\\/]/).pop(), images: places.size, wanted: wanted.length };
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }
}

/** "Saved Title.md and 3 images", and what is missing when not every picture arrived. */
function savedMessage(saved) {
  // The count comes first: confirmations are one line, and a long name is cut off at its end.
  const its = saved.wanted === 1 ? "its image" : "its " + saved.wanted + " images";
  if (!saved.wanted) return "Saved " + saved.name;
  if (saved.images === saved.wanted) return "Saved with " + its + ": " + saved.name;
  if (!saved.images) return "Saved, but " + its + " could not be fetched: " + saved.name;
  return "Saved with " + saved.images + " of " + saved.wanted + " images: " + saved.name;
}

// --------------------------------------------------------------------- links

/**
 * Title and address of a tab's page, for a Markdown link to it. From the page
 * when Excerpt may enter it (the title a clip would carry: "Post" and not
 * "Post | Site"), else what Firefox itself says about the tab.
 */
async function pageLink(tabId) {
  if ((await inject(tabId, 0)).ok) {
    try {
      const got = await call(tabId, 0, "link");
      if (got && got.url) return { ok: true, title: got.title || "", url: got.url, inPage: true };
    } catch {
      // Fall through to the tab itself.
    }
  }
  try {
    const tab = await browser.tabs.get(tabId);
    if (tab && tab.url) return { ok: true, title: tab.title || "", url: tab.url, inPage: false };
  } catch {
    // The tab is gone.
  }
  return { ok: false };
}

/** The shortcut: a Markdown link to the page goes on the clipboard. */
async function copyPageLink(tab) {
  if (!tab || tab.id == null) return;
  const found = pageLink(tab.id);
  let copied = false;
  // As in quickClip: the write starts right away, with a promise for the text.
  try {
    const text = found.then((link) => {
      if (!link.ok) throw new Error("no address");
      return Link.markdown(link.title, link.url);
    });
    await navigator.clipboard.write([new ClipboardItem({ "text/plain": text })]);
    copied = true;
  } catch {
    copied = false;
  }
  const link = await found;
  if (!link.ok) {
    flag("Excerpt can't read the address of this page");
    return;
  }
  if (!copied && link.inPage) copied = await call(tab.id, 0, "copy", Link.markdown(link.title, link.url)).catch(() => false);
  if (!copied) {
    if (link.inPage) say(tab.id, 0, "Could not copy the link", false);
    else flag("Excerpt could not copy the link");
  } else if (link.inPage) {
    say(tab.id, 0, "Copied page link as Markdown", true);
  } else {
    flag("Excerpt copied a link to this page", true);
  }
}

/** The menu entry on a link: that link, as Markdown, goes on the clipboard. Firefox hands over its text and address. */
async function copyLink(tab, text, url) {
  const markdown = Link.markdown(text, url);
  if (!markdown) return;
  let copied = false;
  try {
    await navigator.clipboard.writeText(markdown);
    copied = true;
  } catch {
    copied = false;
  }
  const inPage = !!tab && tab.id != null && (await inject(tab.id, 0)).ok;
  if (!copied && inPage) copied = await call(tab.id, 0, "copy", markdown).catch(() => false);
  if (!copied) {
    if (inPage) say(tab.id, 0, "Could not copy the link", false);
    else flag("Excerpt could not copy the link");
  } else if (inPage) {
    say(tab.id, 0, "Copied link as Markdown", true);
  } else {
    flag("Excerpt copied the link as Markdown", true);
  }
}

// ----------------------------------------------------------------- quick clip

/**
 * Clip without the popup and do what the settings say: copy, save a file, or send it to Obsidian.
 * mode: "auto" (selection if there is one, else the article), "article" or "selection".
 */
async function quickClip(tab, frameId, mode, fallbackText) {
  if (!tab || tab.id == null) return;
  const settings = await Settings.load();
  const request = { mode, settings, fallbackText };
  const clipped = (async () => {
    let result = await clipTab(tab.id, frameId, request);
    // A frame from another site is out of reach for activeTab: use the top page and the plain selected text.
    if (!result.ok && frameId !== 0) result = await clipTab(tab.id, 0, request);
    return result;
  })();

  let copied = false;
  // Obsidian takes the clip from the clipboard too (see ExcerptSettings.obsidianUrl).
  if (settings.quickAction === "copy" || settings.quickAction === "obsidian") {
    // Firefox lets this page write to the clipboard for about five seconds after
    // the click or shortcut. The write is started right away with a promise for
    // the text, so a long article that takes a while to convert still lands.
    try {
      const text = clipped.then((result) => {
        if (!result.ok) throw new Error(result.error);
        return result.text;
      });
      await navigator.clipboard.write([new ClipboardItem({ "text/plain": text })]);
      copied = true;
    } catch {
      copied = false;
    }
  }

  const result = await clipped;
  if (!result.ok) {
    if (result.error === "blocked") flag("Excerpt can't clip this page (Firefox blocks add-ons here)");
    else if (result.error === "empty") say(tab.id, 0, "Nothing to clip here", false);
    else if (result.error === "unsupported") flag("Excerpt can't clip this kind of document");
    else flag("Excerpt could not clip this page");
    return;
  }
  const at = result.frameId || 0;
  const amount = result.words === 1 ? "1 word" : result.words.toLocaleString("en-US") + " words";

  if (settings.quickAction === "save") {
    let message = "Saved " + result.fileName;
    try {
      if (settings.saveImages && await mayDownload()) {
        // With its pictures: the note and a folder for them, in the downloads folder.
        const saved = await saveNote({ fileName: result.fileName, text: result.text, images: result.images, pageUrl: result.url, incognito: tab.incognito });
        if (!saved.ok) throw new Error(saved.error);
        message = savedMessage(saved);
      } else if (result.sandboxed) {
        saveHere(result.fileName, result.text);
      } else {
        await call(tab.id, at, "download", result.fileName, result.text);
      }
    } catch {
      say(tab.id, at, "Could not save the file", false);
      return;
    }
    say(tab.id, at, message, true);
  } else if (settings.quickAction === "obsidian") {
    if (!copied) copied = await call(tab.id, at, "copy", result.text).catch(() => false);
    try {
      // Without the clipboard the text itself goes into the address (fine for a short clip).
      await openObsidian(tab.id, Settings.obsidianUrl(result.fileName, settings, copied ? undefined : result.text));
    } catch {
      say(tab.id, at, "Could not open Obsidian", false);
      return;
    }
    say(tab.id, at, "Sent to Obsidian", true);
  } else {
    if (!copied) copied = await call(tab.id, at, "copy", result.text).catch(() => false);
    if (!copied) {
      say(tab.id, at, "Could not copy. Use Copy in the Excerpt popup instead", false);
      return;
    }
    say(tab.id, at, "Copied " + amount + " as Markdown", true);
  }
  countClip();
}

function createMenus() {
  if (!browser.menus) return;
  browser.menus.removeAll().then(() => {
    browser.menus.create({ id: "clip-selection", title: "Clip selection as Markdown", contexts: ["selection"] });
    browser.menus.create({ id: "clip-page", title: "Clip page as Markdown", contexts: ["page", "frame"] });
    browser.menus.create({ id: "copy-link", title: "Copy link as Markdown", contexts: ["link"] });
  }, () => {});
}

browser.runtime.onInstalled.addListener(createMenus);
browser.runtime.onStartup.addListener(createMenus);

if (browser.menus) {
  browser.menus.onClicked.addListener((info, tab) => {
    if (info.menuItemId === "clip-selection") quickClip(tab, info.frameId || 0, "selection", info.selectionText || "");
    else if (info.menuItemId === "clip-page") quickClip(tab, 0, "article", "");
    else if (info.menuItemId === "copy-link") copyLink(tab, info.linkText, info.linkUrl);
  });
}

if (browser.commands) {
  browser.commands.onCommand.addListener(async (name, tab) => {
    if (name !== "clip" && name !== "copy-link") return;
    const target = tab || (await browser.tabs.query({ active: true, currentWindow: true }))[0];
    if (name === "clip") quickClip(target, 0, "auto", "");
    else copyPageLink(target);
  });
}

// --------------------------------------------------------------------- popup

browser.runtime.onMessage.addListener((msg, sender) => {
  if (!msg || sender.id !== browser.runtime.id) return undefined;
  switch (msg.type) {
    case "excerpt:clip": // an explicit tabId: the popup may run in a tab of its own (tests, screenshots)
      if (!Number.isInteger(msg.tabId)) return Promise.resolve({ ok: false, error: "blocked" });
      return Settings.load().then((settings) => clipTab(msg.tabId, 0, { mode: String(msg.mode || "auto"), settings }));
    case "excerpt:done":
      return countClip();
    case "excerpt:obsidian": // from the popup, which has already put the clip on the clipboard
      if (!Number.isInteger(msg.tabId) || typeof msg.url !== "string" || !msg.url.startsWith("obsidian://new?")) {
        return Promise.resolve({ ok: false });
      }
      return openObsidian(msg.tabId, msg.url).then(() => ({ ok: true }), () => ({ ok: false }));
    case "excerpt:link": // title and address of the popup's page, for its "Copy page link"
      if (!Number.isInteger(msg.tabId)) return Promise.resolve({ ok: false });
      return pageLink(msg.tabId);
    case "excerpt:save": // the popup's Save, when pictures are saved with the note
      if (typeof msg.fileName !== "string" || typeof msg.text !== "string") return Promise.resolve({ ok: false, error: "failed" });
      return (async () => {
        let incognito = false;
        try {
          incognito = Number.isInteger(msg.tabId) && !!(await browser.tabs.get(msg.tabId)).incognito;
        } catch {
          incognito = false;
        }
        const saved = await saveNote({ fileName: msg.fileName, text: msg.text, images: msg.images, pageUrl: msg.pageUrl, incognito })
          .catch(() => ({ ok: false, error: "failed" }));
        return saved.ok ? { ...saved, message: savedMessage(saved) } : saved;
      })();
    default:
      return undefined;
  }
});
