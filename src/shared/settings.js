// Settings shared by the background, the popup and the options page (classic
// script: it puts one object on the global). Everything lives in
// browser.storage.local under "settings".
"use strict";

(() => {
  const DEFAULT_TEMPLATE = [
    "---",
    'title: "{title}"',
    "source: {url}",
    "clipped: {date}",
    "---",
  ].join("\n");

  // What can go into the front matter template, in the order the options page lists it.
  const PLACEHOLDERS = [
    ["title", "Page or article title"],
    ["url", "Address of the page"],
    ["date", "Today's date, like 2026-11-10"],
    ["time", "Time of the clip, like 14:05"],
    ["datetime", "Date and time, like 2026-11-10T14:05:09"],
    ["author", "Author, when the page names one"],
    ["site", "Site name, or the host name"],
    ["description", "The page's own summary, or its first paragraph"],
    ["published", "Publication date, when the page gives one"],
  ];

  const DEFAULTS = Object.freeze({
    headingStyle: "atx", // "atx": # Heading, "setext": underlined (levels 1 and 2 only)
    bullet: "-", // "-", "*" or "+"
    linkStyle: "inline", // "inline": [text](url), "reference": [text][1] with the urls at the end
    images: true,
    titleHeading: true, // start a page clip with "# Title"
    frontMatter: false,
    frontMatterTemplate: DEFAULT_TEMPLATE,
    quickAction: "copy", // what the right-click menu and the shortcut do: "copy", "save" or "obsidian"
    obsidianVault: "", // empty: the vault Obsidian has open
    obsidianFolder: "", // empty: Obsidian's own "Default location for new notes"
    obsidianOpen: true, // show the new note in Obsidian (false: it is made in the background)
    saveImages: false, // saved files: download the clip's pictures next to the note (needs the "downloads" permission)
    saveFolder: "", // a folder inside the downloads folder for those notes; empty: the downloads folder itself
  });

  const CHOICES = {
    headingStyle: ["atx", "setext"],
    bullet: ["-", "*", "+"],
    linkStyle: ["inline", "reference"],
    quickAction: ["copy", "save", "obsidian"],
  };
  const TEMPLATE_MAX = 4000;
  const VAULT_MAX = 200;
  const FOLDER_MAX = 200;

  /**
   * A folder inside the vault, as typed -> "Web/Clippings": / or \ between
   * folders, no empty, "." or ".." parts, and none of the characters that
   * Windows forbids or that break links in Obsidian (# ^ [ ] |).
   */
  function obsidianFolder(text) {
    const parts = String(text == null ? "" : text).normalize("NFC").split(/[\\/]+/)
      .map((p) => p.replace(/[\u0000-\u001F\u007F-\u009F<>:"|?*#^[\]]+/g, " ").replace(/\s+/g, " ").trim().replace(/^[. ]+|[. ]+$/g, ""))
      .filter((p) => p);
    return Array.from(parts.join("/")).slice(0, FOLDER_MAX).join("").replace(/\/+$/, "");
  }

  // What Obsidian puts in the note when it can not read the clipboard (it says so in its docs: e.g. on Linux).
  const OBSIDIAN_FALLBACK = "Excerpt put this clip on your clipboard, but Obsidian could not read it from there. "
    + "Paste it here with Ctrl+V (Cmd+V on a Mac).";
  // The same for Firefox for Android, where a phone has no Ctrl+V.
  const OBSIDIAN_FALLBACK_ANDROID = "Excerpt put this clip on your clipboard, but Obsidian could not read it from there. "
    + "Paste it here: long-press and choose Paste.";

  /**
   * The obsidian:// address that asks Obsidian to make a note of a clip, as its
   * documentation describes the "new" action (help.obsidian.md/uri). The clip
   * itself goes on the clipboard first and "clipboard" tells Obsidian to take
   * it from there, the way the official Obsidian Web Clipper does it: a long
   * article does not fit in an address. Only when the clipboard can not be used
   * is the text passed as "content" instead. `android`: the note's fallback line
   * tells how to paste on a phone.
   */
  function obsidianUrl(fileName, settings, text, android) {
    const s = normalize(settings);
    const name = String(fileName || "clip.md").replace(/\.md$/i, "");
    const folder = obsidianFolder(s.obsidianFolder);
    const enc = encodeURIComponent;
    const parts = [folder ? "file=" + enc(folder + "/" + name) : "name=" + enc(name)];
    if (s.obsidianVault) parts.push("vault=" + enc(s.obsidianVault));
    if (!s.obsidianOpen) parts.push("silent=true");
    if (typeof text === "string") parts.push("content=" + enc(text));
    else parts.push("clipboard", "content=" + enc(android ? OBSIDIAN_FALLBACK_ANDROID : OBSIDIAN_FALLBACK));
    return "obsidian://new?" + parts.join("&");
  }

  /** Stored value (anything) to a complete, valid settings object. */
  function normalize(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const out = { ...DEFAULTS };
    for (const [key, allowed] of Object.entries(CHOICES)) {
      if (allowed.includes(src[key])) out[key] = src[key];
    }
    for (const key of ["images", "titleHeading", "frontMatter", "obsidianOpen", "saveImages"]) {
      if (typeof src[key] === "boolean") out[key] = src[key];
    }
    if (typeof src.frontMatterTemplate === "string") {
      out.frontMatterTemplate = src.frontMatterTemplate.slice(0, TEMPLATE_MAX);
    }
    if (typeof src.obsidianVault === "string") out.obsidianVault = src.obsidianVault.replace(/[\u0000-\u001F]/g, "").trim().slice(0, VAULT_MAX);
    if (typeof src.obsidianFolder === "string") out.obsidianFolder = obsidianFolder(src.obsidianFolder);
    // The same clean-up fits a folder for saved files: nothing a file system or Firefox refuses.
    if (typeof src.saveFolder === "string") out.saveFolder = obsidianFolder(src.saveFolder);
    return out;
  }

  async function load() {
    try {
      const got = await browser.storage.local.get("settings");
      return normalize(got.settings);
    } catch {
      return { ...DEFAULTS };
    }
  }

  // Saves from one page run one after another: each reads the settings, merges
  // its change and writes them back, so two at once would lose one change
  // (typing a folder, then ticking a box right away).
  let saving = Promise.resolve();

  /** Merge a change into the stored settings. Returns the new settings. */
  function save(patch) {
    const run = saving.then(async () => {
      const next = normalize({ ...(await load()), ...patch });
      await browser.storage.local.set({ settings: next });
      return next;
    });
    saving = run.catch(() => {});
    return run;
  }

  globalThis.ExcerptSettings = {
    DEFAULTS, DEFAULT_TEMPLATE, PLACEHOLDERS, TEMPLATE_MAX, VAULT_MAX, FOLDER_MAX, OBSIDIAN_FALLBACK, OBSIDIAN_FALLBACK_ANDROID,
    normalize, load, save, obsidianFolder, obsidianUrl,
  };
})();
