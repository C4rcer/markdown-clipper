// A Markdown link to a page, or to a link on a page: [text](address).
// Classic script, used by the background and the popup: it puts one object on
// the global.
"use strict";

(() => {
  const WORD = /[\p{L}\p{N}]/u;
  const percent = (ch) => "%" + ch.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0");

  /**
   * Characters that would end a (address) early are percent-encoded: every
   * Markdown reader agrees on those. The same rule as in content/markdown.js.
   */
  const destination = (url) => String(url).replace(/[()<>\s]/g, percent);

  /**
   * A path to a file next to the note, for use as a link address. Each part is
   * a real file or folder name, so the characters an address gives a meaning
   * to are encoded as well (a "#" in a name would cut the path short).
   */
  const relativePath = (parts) => parts.map((p) => String(p).replace(/[%#?()<>[\]\s]/g, percent)).join("/");

  /** Link text in which nothing is read as Markdown. */
  function escapeText(text) {
    return String(text)
      .replace(/[\\*`[\]]/g, "\\$&")
      // An underscore inside a word is a plain underscore to every reader. At the edge of a word it starts emphasis.
      .replace(/_/g, (mark, at, all) => (WORD.test(all[at - 1] || "") && WORD.test(all[at + 1] || "") ? mark : "\\_"))
      // "<b>" would be read as HTML and vanish from the text. "a < b" is left alone.
      .replace(/<(?=[A-Za-z/!?])/g, "\\<");
  }

  /**
   * "[text](address)". With no text, or text that is only the address again,
   * the address stands by itself in angle brackets, which is a link too.
   */
  function markdown(text, url) {
    const href = String(url == null ? "" : url).trim();
    if (!href) return "";
    const label = String(text == null ? "" : text).replace(/\s+/g, " ").trim();
    if (!label || label === href) {
      if (/^[a-z][a-z0-9+.-]{1,31}:[^\s<>]*$/i.test(href)) return "<" + href + ">";
      return "[" + escapeText(href) + "](" + destination(href) + ")";
    }
    return "[" + escapeText(label) + "](" + destination(href) + ")";
  }

  globalThis.ExcerptLink = { markdown, escapeText, destination, relativePath };
})();
