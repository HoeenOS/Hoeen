/* Hoeen (package hoeen-look): the start page's side of its one search field. hoeen.cfg registers this actor for
   about:newtab and about:home, and turns the page's search field into a real one (no handoff to the address bar,
   which Hoeen shows only while an address is written). When the page shows it tells the parent, which answers
   "Hoeen:FocusSearch" when the page should take the keyboard (a new tab). An address written into the field (a
   word with a dot, localhost, an IP, a scheme) opens as the address bar would open it; anything else is searched by
   the field itself, with its suggestions. */

const ADDRESS = /^(?:[a-z][a-z0-9+.-]*:\/\/\S+|(?:localhost|\[[0-9a-f:]+\]|\d{1,3}(?:\.\d{1,3}){3}|[\p{L}\p{N}-]+(?:\.[\p{L}\p{N}-]+)*\.[\p{L}]{2,})(?::\d+)?(?:[/?#]\S*)?)$/iu;

// Hoeen's look inside the field's shadow tree (a user stylesheet doesn't reach in): the field see-through on the page's
// glass pill (hoeen-newtab.css), its suggestions a rounded glass card under it
const STYLE = `
  :host {
    --hoeen-popup: rgb(40, 40, 44);
    --hoeen-popup-edge: rgba(255, 255, 255, 0.10);
    --hoeen-popup-line: rgba(255, 255, 255, 0.07);
    --hoeen-popup-shadow: 0 18px 48px rgba(0, 0, 0, 0.55), 0 4px 12px rgba(0, 0, 0, 0.3);
    --hoeen-selected: color-mix(in srgb, AccentColor 55%, transparent);
  }
  @media (prefers-color-scheme: light) {
    :host {
      --hoeen-popup: rgb(255, 255, 255);
      --hoeen-popup-edge: rgba(0, 0, 0, 0.06);
      --hoeen-popup-line: rgba(0, 0, 0, 0.06);
      --hoeen-popup-shadow: 0 18px 48px rgba(30, 40, 70, 0.18), 0 4px 12px rgba(30, 40, 70, 0.10);
      --hoeen-selected: color-mix(in srgb, AccentColor 25%, transparent);
    }
  }
  #newtab-search-text {
    background-color: transparent !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }
  .contentSearchSuggestionTable,
  .contentSearchSuggestionTable > * {
    background-color: var(--hoeen-popup) !important;
  }
  .contentSearchSuggestionTable {
    margin-block-start: 10px !important;
    border: none !important;
    border-radius: 18px !important;
    overflow: hidden !important;
    background: var(--hoeen-popup) !important;
    box-shadow: var(--hoeen-popup-shadow), inset 0 0 0 1px var(--hoeen-popup-edge) !important;
  }
  .contentSearchSuggestionTable :is(.contentSearchHeader, .contentSearchOneOffsTable, #contentSearchSettingsButton,
                                    .contentSearchSuggestionsContainer) {
    background: transparent !important;
    border-color: var(--hoeen-popup-line) !important;
  }
  .contentSearchSuggestionRow > td {
    padding-block: 7px !important;
  }
  :is(.contentSearchSuggestionRow, .contentSearchOneOffItem, #contentSearchSettingsButton).selected {
    background: var(--hoeen-selected) !important;
  }
`;

export class HoeenNewTabChild extends JSWindowActorChild {
  handleEvent(event) {
    if (event.type === "pageshow") {
      this.sendAsyncMessage("Hoeen:Shown");
    }
  }

  // the search field: a real input in the shadow tree of <content-search-handoff-ui nonhandoff>
  field() {
    const host = this.document?.querySelector("content-search-handoff-ui");
    const root = host?.openOrClosedShadowRoot ?? host?.shadowRoot;
    return root?.querySelector("#newtab-search-text") ?? null;
  }

  receiveMessage(message) {
    if (message.name !== "Hoeen:FocusSearch") {
      return;
    }
    // the field comes with the page's script: tried for a while until it is there
    const focus = tries => {
      const field = this.field();
      if (field) {
        this.watch(field);
        field.focus();
      } else if (tries > 0) {
        this.contentWindow?.setTimeout(() => focus(tries - 1), 100);
      }
    };
    focus(50);
  }

  watch(field) {
    if (this.watched === field) {
      return;
    }
    this.watched = field;
    const root = field.getRootNode();
    if (root && !root.querySelector("style.hoeen")) {
      const style = this.document.createElement("style");
      style.className = "hoeen";
      style.textContent = STYLE;
      root.appendChild(style);
    }
    field.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) {
        return;
      }
      const text = field.value.trim();
      if (ADDRESS.test(text)) {
        event.preventDefault();
        event.stopImmediatePropagation();
        this.sendAsyncMessage("Hoeen:Open", { text });
      }
    }, true);
  }
}
