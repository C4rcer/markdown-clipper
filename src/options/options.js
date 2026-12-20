import { wireSupportLinks } from "../shared/support.js";
import { renderMoreAddons } from "../shared/more-addons.js";

const Settings = globalThis.ExcerptSettings;
const $ = (id) => document.getElementById(id);
const RADIOS = ["headingStyle", "bullet", "linkStyle", "quickAction"];
const CHECKS = ["images", "titleHeading", "frontMatter", "obsidianOpen"];
const TEXTS = ["obsidianVault", "obsidianFolder", "saveFolder"]; // saved while typing, shown cleaned up once left
const DOWNLOADS = { permissions: ["downloads"] };
const EXAMPLE_TITLE = "How Tidal Clocks Work";
let saveTimer = 0;
const textTimers = {};

// Firefox for Android? Asked once. Desktop Firefox answers win, mac, linux or openbsd.
const platform = browser.runtime.getPlatformInfo().then((info) => info.os === "android", () => false);
const ANDROID_OBSIDIAN_ASK = "The Obsidian app needs to be installed on this device. "
  + "Firefox may ask to open it when you go back to the page you clipped.";

function showObsidianExample(settings) {
  const folder = settings.obsidianFolder;
  const where = folder ? `the folder ${folder}` : "Obsidian's default location for new notes";
  const vault = settings.obsidianVault ? `the vault "${settings.obsidianVault}"` : "the vault Obsidian has open";
  $("obsidianEg").textContent = `A clip of "${EXAMPLE_TITLE}" becomes the note ${EXAMPLE_TITLE}.md in ${where}, in ${vault}.`;
}

/** May Excerpt download files? Asked for when "Save a clip's images" is ticked; Firefox's own add-ons page can take it back. */
async function mayDownload() {
  try {
    return await browser.permissions.contains(DOWNLOADS);
  } catch {
    return false;
  }
}

function showSaveExample(settings, on) {
  const where = settings.saveFolder ? `the folder ${settings.saveFolder} in your downloads` : "your downloads folder";
  $("saveEg").textContent = on
    ? `A clip of "${EXAMPLE_TITLE}" is saved as ${EXAMPLE_TITLE}.md in ${where}, with its pictures in the folder ${EXAMPLE_TITLE}.assets next to it.`
    : "Off: Save writes the note alone, where Firefox puts your downloads, and its pictures stay on the web.";
  const note = on && !settings.images ? 'Clips have no pictures at the moment: "Keep images" is off under Markdown style.' : "";
  if (note || !$("saveImagesNote").dataset.said) {
    $("saveImagesNote").textContent = note;
    $("saveImagesNote").hidden = !note;
  }
}

async function load() {
  const settings = await Settings.load();
  // Ticked only while Firefox still lets Excerpt download files.
  const withImages = settings.saveImages && await mayDownload();
  $("saveImages").checked = withImages;
  $("saveFolder").disabled = !withImages;
  showSaveExample(settings, withImages);
  for (const name of RADIOS) {
    for (const input of document.querySelectorAll(`input[name="${name}"]`)) input.checked = input.value === settings[name];
  }
  for (const id of CHECKS) $(id).checked = settings[id];
  // Leave a box alone while the user is typing in it.
  if (document.activeElement !== $("template")) $("template").value = settings.frontMatterTemplate;
  // Nor one whose typing has not been saved yet.
  for (const id of TEXTS) if (document.activeElement !== $(id) && !textTimers[id]) $(id).value = settings[id];
  $("templateReset").disabled = settings.frontMatterTemplate === Settings.DEFAULT_TEMPLATE;
  showObsidianExample(settings);
}

function saveTemplate() {
  clearTimeout(saveTimer);
  saveTimer = 0;
  $("templateState").textContent = "Saved";
  return Settings.save({ frontMatterTemplate: $("template").value });
}

function saveText(id) {
  clearTimeout(textTimers[id]);
  textTimers[id] = 0;
  return Settings.save({ [id]: $(id).value });
}

wireSupportLinks();
renderMoreAddons(document.getElementById("moreAddons")).catch(() => {});

for (const [name, what] of Settings.PLACEHOLDERS) {
  const dt = document.createElement("dt");
  dt.textContent = "{" + name + "}";
  const dd = document.createElement("dd");
  dd.textContent = what;
  $("placeholders").append(dt, dd);
}
$("template").maxLength = Settings.TEMPLATE_MAX;
$("obsidianVault").maxLength = Settings.VAULT_MAX;
$("obsidianFolder").maxLength = Settings.FOLDER_MAX;
$("saveFolder").maxLength = Settings.FOLDER_MAX;

// Firefox only shows its permission question from inside the click itself, so this box has a handler of its own.
$("saveImages").addEventListener("change", async (e) => {
  const box = e.target;
  const note = $("saveImagesNote");
  delete note.dataset.said;
  if (!box.checked) {
    await Settings.save({ saveImages: false });
    try {
      await browser.permissions.remove(DOWNLOADS); // not needed for anything else
    } catch {
      // Then it stays until the user removes it in Firefox.
    }
    return;
  }
  let allowed = false;
  try {
    allowed = await browser.permissions.request(DOWNLOADS);
  } catch {
    allowed = false;
  }
  if (!allowed) {
    box.checked = false;
    note.textContent = "Not turned on: Excerpt can only fetch the pictures when Firefox lets it download files.";
    note.dataset.said = "1";
    note.hidden = false;
    return;
  }
  await Settings.save({ saveImages: true });
});

document.addEventListener("change", (e) => {
  const input = e.target;
  if (input.type === "radio" && RADIOS.includes(input.name)) Settings.save({ [input.name]: input.value });
  else if (input.type === "checkbox" && CHECKS.includes(input.id)) Settings.save({ [input.id]: input.checked });
});

$("template").addEventListener("input", () => {
  $("templateState").textContent = "";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveTemplate, 400);
});
$("template").addEventListener("blur", () => {
  if (saveTimer) saveTemplate();
});
$("templateReset").addEventListener("click", async () => {
  clearTimeout(saveTimer);
  saveTimer = 0;
  $("template").value = Settings.DEFAULT_TEMPLATE;
  await Settings.save({ frontMatterTemplate: Settings.DEFAULT_TEMPLATE });
  $("templateState").textContent = "Back to the default";
});

for (const id of TEXTS) {
  $(id).addEventListener("input", () => {
    clearTimeout(textTimers[id]);
    textTimers[id] = setTimeout(() => saveText(id), 400);
  });
  $(id).addEventListener("blur", async () => {
    if (textTimers[id]) await saveText(id);
    $(id).value = (await Settings.load())[id]; // show what was kept of it
  });
}

browser.storage.onChanged.addListener((changes, area) => {
  if (area === "local" && changes.settings) load();
});
// The permission can be given and taken back on Firefox's own add-ons page too.
browser.permissions.onAdded.addListener(load);
browser.permissions.onRemoved.addListener(load);

if (browser.commands) {
  browser.commands.getAll().then((all) => {
    const cmd = all.find((c) => c.name === "clip");
    if (cmd && cmd.shortcut) $("shortcut").textContent = cmd.shortcut;
    const link = all.find((c) => c.name === "copy-link");
    if (link && link.shortcut) $("linkShortcut").textContent = link.shortcut;
  }, () => {});
}
// Firefox for Android has no right-click menu and no shortcuts for add-ons.
if (!browser.menus && !browser.commands) $("quickCard").hidden = true;

// On Android the pictures can not be saved (an add-on's download gets no answer there), and
// Obsidian is an app that has to be installed.
platform.then((android) => {
  if (!android) return;
  $("filesCard").hidden = true;
  $("obsidianAsk").textContent = ANDROID_OBSIDIAN_ASK;
});

load();
