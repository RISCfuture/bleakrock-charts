"use strict";

// One top-layer bubble can escape scrolling panels and Leaflet's transformed
// panes. Put it inside the active dialog so it remains accessible there.
function helpButton(id, name, text) {
  const node = document.createElement("button");
  node.type = "button";
  node.id = id;
  node.className = "help";
  node.append(icon("circle-question-mark"));
  node.setAttribute("aria-label", name);
  node.dataset.help = text;
  return node;
}

function installHelp() {
  const tip = document.createElement("div");
  tip.id = "atlas-tip";
  tip.popover = "manual";
  tip.setAttribute("role", "tooltip");
  let current, pinned, timer, anchor;

  function close() {
    clearTimeout(timer);
    if (!current) return;
    resize.disconnect();
    changes.disconnect();
    current.removeAttribute("aria-describedby");
    current = null;
    pinned = false;
    tip.remove();
  }

  function place() {
    if (!current) return;
    const box = current.getBoundingClientRect();
    if (!box.width || !box.height || !current.dataset.help) return close();
    if (tip.textContent !== current.dataset.help) tip.textContent = current.dataset.help;
    anchor = box;
    const gap = 6, pad = 8;
    const left = (box.left + box.right - tip.offsetWidth) / 2;
    const above = box.top - gap - tip.offsetHeight;
    const y = above >= pad ? above : box.bottom + gap;
    tip.style.left = Math.max(pad, Math.min(left, innerWidth - tip.offsetWidth - pad)) + "px";
    tip.style.top = Math.max(pad, Math.min(y, innerHeight - tip.offsetHeight - pad)) + "px";
  }

  const resize = new ResizeObserver(place);
  const changes = new MutationObserver(place);
  function open(control) {
    clearTimeout(timer);
    if (control === current) return;
    close();
    current = control;
    (control.closest("dialog") || document.body).append(tip);
    tip.textContent = control.dataset.help;
    control.setAttribute("aria-describedby", tip.id);
    tip.showPopover();
    place();
    resize.observe(control);
    changes.observe(control, {attributes:true, attributeFilter:["data-help"]});
  }

  const trigger = event => event.target.closest?.("button.help[data-help]");
  document.addEventListener("pointerover", event => {
    if (event.pointerType === "touch") return;
    if (event.target === tip) clearTimeout(timer);
    else if (trigger(event)) open(trigger(event));
  });
  document.addEventListener("pointerout", event => {
    if (!current || pinned || (event.target !== current && event.target !== tip)) return;
    if (!current.matches(":focus-visible")) timer = setTimeout(close, 150);
  });
  document.addEventListener("focusin", event => {
    const control = trigger(event);
    if (control && control.matches(":focus-visible")) open(control);
  });
  document.addEventListener("focusout", event => {
    if (event.target === current && event.relatedTarget !== tip) close();
  });
  document.addEventListener("pointerdown", event => {
    if (event.target !== current && event.target !== tip) close();
  }, true);
  document.addEventListener("click", event => {
    const control = trigger(event);
    if (!control) return;
    event.stopPropagation();
    if (control === current && pinned) return close();
    open(control);
    pinned = true;
  }, true);
  document.addEventListener("keydown", event => {
    if (current && event.key === "Escape") {
      event.preventDefault();
      event.stopImmediatePropagation();
      close();
    }
  }, true);
  document.addEventListener("scroll", event => {
    if (!current || !event.target.contains(current)) return;
    // A scroll that brought a button into view can be delivered after its tap.
    const box = current.getBoundingClientRect();
    if (box.top !== anchor.top || box.left !== anchor.left) close();
  }, true);
  window.addEventListener("resize", close);

  // A live update may replace an entire panel, including the active button.
  return (panel, render) => {
    const id = current && panel.contains(current) && current.id;
    const wasPinned = pinned;
    render();
    const replacement = id && document.getElementById(id);
    if (replacement) {
      open(replacement);
      pinned = wasPinned;
    }
  };
}

const preserveHelp = installHelp();
