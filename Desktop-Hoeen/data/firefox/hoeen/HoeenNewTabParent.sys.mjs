/* Hoeen (package hoeen-look): the browser's side of the start page's one search field (HoeenNewTabChild). */

export class HoeenNewTabParent extends JSWindowActorParent {
  receiveMessage(message) {
    const browser = this.browsingContext.top.embedderElement;
    if (message.name === "Hoeen:Shown") {
      focusStartPageSearch(browser);
    } else if (message.name === "Hoeen:Open" && browser && typeof message.data?.text === "string") {
      // as the address bar opens what is written into it (fixed up: "example.org" → https://example.org/)
      browser.fixupAndLoadURIString(message.data.text, {
        triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
      });
    }
  }
}

/** the start page in front: the keyboard into its search field instead of the (hidden) address bar, when Firefox put
    it there with nothing written */
export function focusStartPageSearch(browser) {
  // the window's globals (gBrowser, gURLBar) aren't seen from here: through the browser element and its document
  const tabbrowser = browser?.getTabBrowser?.();
  if (!tabbrowser || tabbrowser.selectedBrowser !== browser) {
    return;
  }
  if (!/^about:(newtab|home)\b/.test(browser.currentURI?.spec ?? "")) {
    return;
  }
  const urlbar = browser.ownerDocument.getElementById("urlbar");
  if (urlbar && urlbar.focused && !urlbar.value) {
    urlbar.blur();
    browser.focus();
    browser.browsingContext?.currentWindowGlobal?.getActor("HoeenNewTab")?.sendAsyncMessage("Hoeen:FocusSearch");
  }
}
