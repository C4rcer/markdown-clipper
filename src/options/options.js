import { wireSupportLinks } from "../shared/support.js";
import { renderMoreAddons } from "../shared/more-addons.js";

const Settings = globalThis.ExcerptSettings;
const $ = (id) => document.getElementById(id);
const RADIOS = ["headingStyle", "bullet", "linkStyle", "quickAction"];
const CHECKS = ["images", "titleHeading", "frontMatter", "obsidianOpen"];
const TEXTS = ["obsidianVault", "obsidianFolder"]; // saved while typing, shown cleaned up once left
const EXAMPLE_TITLE = "How Tidal Clocks Work";
let saveTimer = 0;
const textTimers = {};

function showObsidianExample(settings) {
  const folder = settings.obsidianFolder;
  const where = folder ? `the folder ${folder}` : "Obsidian's default location for new notes";
  const vault = settings.obsidianVault ? `the vault "${settings.obsidianVault}"` : "the vault Obsidian has open";
  $("obsidianEg").textContent = `A clip of "${EXAMPLE_TITLE}" becomes the note ${EXAMPLE_TITLE}.md in ${where}, in ${vault}.`;
}

async function load() {
  const settings = await Settings.load();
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

if (browser.commands) {
  browser.commands.getAll().then((all) => {
    const cmd = all.find((c) => c.name === "clip");
    if (cmd && cmd.shortcut) $("shortcut").textContent = cmd.shortcut;
  }, () => {});
}

load();
