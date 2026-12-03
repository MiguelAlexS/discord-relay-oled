const view = document.querySelector("#view");
let source;
let state;

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function button(text, action) {
  const node = element("button", text);
  node.addEventListener("click", action);
  return node;
}

function show(next) {
  state = next;
  view.dataset.state = state;
  wakeSync();
}

// Wake Lock: held only while Watching a visible page. States and transitions: architecture.md.
const wake = {state: null, sentinel: null};

function wakeEnter(next) {
  wake.state = next;
  document.documentElement.dataset.wakeLock = next;
}

function wakeWanted() {
  return state === "Watching" && document.visibilityState === "visible";
}

function wakeSync() {
  if (wake.state === "Off" && wakeWanted()) {
    wakeEnter("Requesting");
    navigator.wakeLock.request("screen").then(sentinel => {
      wake.sentinel = sentinel;
      wakeEnter("Held");
      // The browser releases the lock itself when the page is hidden.
      sentinel.addEventListener("release", () => {
        if (wake.sentinel !== sentinel) return;
        wake.sentinel = null;
        wakeEnter("Off");
        wakeSync();
      });
      wakeSync();
    }, () => wakeEnter("Off"));  // retried on the next state or visibility change
  } else if (wake.state === "Held" && !wakeWanted()) {
    const sentinel = wake.sentinel;
    wake.sentinel = null;
    wakeEnter("Off");
    sentinel.release();
  }
  // Requesting decides when the request settles; Unsupported never changes.
}

wakeEnter("wakeLock" in navigator ? "Off" : "Unsupported");
document.addEventListener("visibilitychange", wakeSync);

// Fullscreen: the browser only grants it on a user gesture, so any tap asks for it. Chrome drops it
// when the page is hidden and the next tap asks again. The browser holds the state, not the page.
document.addEventListener("click", () => {
  if (document.fullscreenEnabled && !document.fullscreenElement) {
    document.documentElement.requestFullscreen({navigationUI: "hide"}).catch(() => {});
  }
});

// Burn-in: the whole view steps around a small orbit, a few px at a time, every few minutes.
const DRIFT = [[0, 0], [2, 1], [3, 3], [1, 4], [-1, 3], [-3, 2], [-2, 0], [-1, -2]];
const DRIFT_MS = 3 * 60 * 1000;
let drift = 0;
setInterval(() => {
  drift = (drift + 1) % DRIFT.length;
  const [x, y] = DRIFT[drift];
  view.style.transform = `translate(${x}px, ${y}px)`;
}, DRIFT_MS);

// Only on-screen videos decode, which saves the phone's battery.
const visibility = new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    if (isIntersecting) target.play().catch(() => {});
    else target.pause();
  }
});
let pinned = true;

function megabytes(bytes) {
  return bytes < 1048576 ? Math.max(1, Math.round(bytes / 1024)) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
}

function placeholder(file) {
  return element("small", "[file: " + file.name + (file.size == null ? "" : ", " + megabytes(file.size)) + "]");
}

function mediaNode(src, kind, width, height, fallback) {
  const node = document.createElement(kind === "video" ? "video" : "img");
  if (kind === "video") {
    node.muted = node.defaultMuted = node.loop = node.playsInline = true;
    node.setAttribute("muted", "");
    node.setAttribute("playsinline", "");
    visibility.observe(node);
  } else {
    node.alt = "";
    node.decoding = "async";
  }
  if (width && height) {
    node.width = width;
    node.height = height;
  }
  node.addEventListener(kind === "video" ? "loadedmetadata" : "load", () => {
    const list = node.closest("section");
    if (pinned && list) list.scrollTop = list.scrollHeight;
  }, {once: true});
  node.addEventListener("error", () => {
    visibility.unobserve(node);
    node.replaceWith(fallback());
  }, {once: true});
  node.src = src;
  return node;
}

function mediaBlock(item) {
  const block = document.createElement("div");
  block.className = "media";
  for (const file of item.attachments) {
    block.append(file.media
      ? mediaNode(file.media, file.kind, file.w, file.h, () => placeholder(file))
      : placeholder(file));
  }
  for (const embed of item.embeds) {
    if (embed.media) block.append(mediaNode(embed.media, embed.kind, null, null, () => document.createTextNode("")));
    if (embed.title) block.append(element("b", embed.title));
    if (embed.description) block.append(element("span", embed.description));
  }
  return block;
}

const clock = new Intl.DateTimeFormat(undefined, {hour: "2-digit", minute: "2-digit"});

function setBody(body, text, edited) {
  body.textContent = text;
  if (edited) body.append(element("small", " (edited)"));
}

function setReaction(group, emoji, count) {
  const chip = Array.from(group.children).find(node => node.dataset.emoji === emoji);
  if (!count) {
    chip?.remove();
    return;
  }
  const node = chip || document.createElement("span");
  node.dataset.emoji = emoji;
  node.textContent = emoji + " " + count;
  if (!chip) group.append(node);
}

function messageRow(message) {
  const row = document.createElement("article");
  row.dataset.id = message.id;
  const time = element("time", clock.format(new Date(message.ts)));
  time.dateTime = message.ts;
  const body = document.createElement("p");
  setBody(body, message.content, message.edited);
  const reactions = document.createElement("div");
  reactions.className = "reactions";
  for (const {emoji, count} of message.reactions) setReaction(reactions, emoji, count);
  if (message.reply_to) {
    const {author, snippet} = message.reply_to;
    row.append(element("small", "↪ " + (author ? author + ": " : "") + snippet));
    row.lastChild.className = "reply";
  }
  row.append(element("strong", message.author.name), time, body, mediaBlock(message), reactions);
  return row;
}

function connect(channel) {
  source?.close();
  visibility.disconnect();
  pinned = true;
  const mode = channel ? "Watching" : "Picking";
  show(mode);
  const title = channel
    ? button("#" + channel.name, () => {
        localStorage.removeItem("channel");
        connect(null);
      })
    : element("h1", "Channels");
  const content = element("section", channel ? "Loading history…" : "Loading channels…");
  view.classList.toggle("watch", Boolean(channel));
  view.replaceChildren(title, content);
  content.addEventListener("scroll", () => {
    pinned = content.scrollHeight - content.scrollTop - content.clientHeight < 48;
  }, {passive: true});
  const stream = new EventSource(channel ? "/events?channel=" + encodeURIComponent(channel.id) : "/events");
  source = stream;
  const rowFor = id => content.querySelector(`article[data-id="${CSS.escape(id)}"]`);
  stream.addEventListener("edit", event => {
    const change = JSON.parse(event.data);
    const row = rowFor(change.id);
    if (!row) return;
    setBody(row.querySelector("p"), change.content, change.edited);
    const old = row.querySelector(".media");
    for (const video of old.querySelectorAll("video")) visibility.unobserve(video);
    old.replaceWith(mediaBlock(change));
  });
  stream.addEventListener("delete", event => {
    for (const id of JSON.parse(event.data).ids) rowFor(id)?.classList.add("deleted");
  });
  for (const type of ["reaction", "reaction_clear"]) {
    stream.addEventListener(type, event => {
      const {message, emoji, count} = JSON.parse(event.data);
      const group = rowFor(message)?.querySelector(".reactions");
      if (!group) return;
      if (emoji === null) group.replaceChildren();
      else setReaction(group, emoji, count);
    });
  }
  stream.onopen = () => show(mode);
  stream.onerror = event => {
    if (event.data) {
      content.textContent = JSON.parse(event.data).detail;
    } else {
      show("Reconnecting");
    }
  };
  stream.addEventListener("channels", event => {
    const {guilds} = JSON.parse(event.data);
    content.replaceChildren();
    if (!guilds.length) content.textContent = "No readable channels.";
    for (const guild of guilds) {
      content.append(element("h2", guild.name));
      for (const entry of guild.channels) {
        const row = button("#" + entry.name, () => {
          localStorage.setItem("channel", JSON.stringify(entry));
          connect(entry);
        });
        row.dataset.channel = entry.id;
        content.append(row);
      }
    }
  });
  stream.addEventListener("history", event => {
    const {messages} = JSON.parse(event.data);
    content.replaceChildren();
    for (const message of messages) content.append(messageRow(message));
    if (!messages.length) content.append(element("small", "No messages yet."));
    content.scrollTop = content.scrollHeight;
  });
  stream.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (!content.firstElementChild?.matches("article")) content.replaceChildren();
    // Usually an append. Delayed arrivals still belong in snowflake order.
    const id = BigInt(message.id);
    let previous = content.lastElementChild;
    while (previous && BigInt(previous.dataset.id) > id) previous = previous.previousElementSibling;
    if (previous?.dataset.id === message.id) return;
    content.insertBefore(messageRow(message), previous ? previous.nextSibling : content.firstChild);
    content.scrollTop = content.scrollHeight;
  });
}

let saved;
try {
  saved = JSON.parse(localStorage.getItem("channel"));
} catch {
  localStorage.removeItem("channel");
}
connect(saved && /^\d+$/.test(saved.id) ? saved : null);
