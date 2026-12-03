"""Build JSON protocol events without performing I/O."""
from dataclasses import dataclass, field

import discord

from .media import FETCH_MAX_BYTES, key


@dataclass(frozen=True)
class Event:
    name: str
    payload: dict
    # (source URL, kind) behind each /media/<key> in the payload; registered when the event is sent.
    sources: tuple = field(default=(), compare=False)


def error(code, detail):
    return Event("error", {"code": code, "detail": detail})


def channels(readable):
    guilds = {}
    for channel in readable:
        guild = guilds.setdefault(channel.guild.id, {
            "id": str(channel.guild.id), "name": channel.guild.name, "channels": []})
        guild["channels"].append({"id": str(channel.id), "name": channel.name,
                                  "category": channel.category.name if channel.category else None})
    return Event("channels", {"guilds": list(guilds.values())})


def emoji_name(emoji):
    return f":{emoji.name}:" if getattr(emoji, "id", None) else str(emoji)


def media_ref(url, kind, sources):
    sources.append((url, kind))
    return "/media/" + key(url, kind)


def attachment_kind(item):
    content_type = (item.content_type or "").split(";")[0].strip().lower()
    if item.is_spoiler() or item.size > FETCH_MAX_BYTES:
        return "file"
    if content_type in ("image/gif", "image/png") and item.flags.animated:
        return "video"
    if content_type.startswith("image/") and content_type != "image/svg+xml":
        return "image"
    if content_type.startswith("video/"):
        return "video"
    return "file"


def attachments(item, sources):
    result = []
    for a in item.attachments:
        kind = attachment_kind(a)
        result.append({"kind": kind, "media": None if kind == "file" else media_ref(a.url, kind, sources),
                       "name": a.filename, "size": a.size, "w": a.width, "h": a.height})
    return result


def embeds(item, sources):
    result = []
    for e in item.embeds:
        kind = url = None
        if e.type == "gifv" or (e.type == "video" and e.video.proxy_url):
            kind, url = "video", e.video.proxy_url or e.video.url
        if not url:  # link previews, and players such as YouTube: show the still image
            kind = "image"
            url = e.image.proxy_url or e.image.url or e.thumbnail.proxy_url or e.thumbnail.url
        gifv = e.type == "gifv"  # Discord shows a gifv as the bare GIF, without its title
        result.append({"title": None if gifv else e.title, "description": None if gifv else e.description,
                       "media": media_ref(url, kind, sources) if url else None,
                       "kind": kind if url else None})
    return result


def content(item):
    """Clean text, minus a bare gifv URL: Discord shows only the GIF for those."""
    text = item.content.strip()
    if text and any(e.type == "gifv" and e.url == text for e in item.embeds):
        return ""
    return item.clean_content


SNIPPET_CHARS = 60


def snippet(item):
    text = " ".join(content(item).split())
    if not text:
        text = ("[GIF]" if any(e.type == "gifv" for e in item.embeds) else
                f"[{item.attachments[0].filename}]" if item.attachments else
                f"[sticker: {item.stickers[0].name}]" if item.stickers else
                "[embed]" if item.embeds else "")
    return text if len(text) <= SNIPPET_CHARS else text[:SNIPPET_CHARS] + "…"


def reply_to(item):
    """The replied-to message comes inside the reply's own payload, so it needs no lookup or history."""
    if item.type is not discord.MessageType.reply or item.reference is None:
        return None
    target = item.reference.resolved
    if isinstance(target, discord.Message):
        return {"author": target.author.display_name, "snippet": snippet(target)}
    if isinstance(target, discord.DeletedReferencedMessage):
        return {"author": None, "snippet": "Original message was deleted"}
    return {"author": None, "snippet": "Original message could not be loaded"}


def message(item, sources):
    totals = {}
    for reaction in item.reactions:
        name = emoji_name(reaction.emoji)
        totals[name] = totals.get(name, 0) + reaction.count
    return {"id": str(item.id), "channel": str(item.channel.id),
            "ts": item.created_at.isoformat(), "content": content(item),
            "author": {"id": str(item.author.id), "name": item.author.display_name,
                       "bot": item.author.bot},
            "edited": item.edited_at is not None, "reply_to": reply_to(item),
            "attachments": attachments(item, sources),
            "embeds": embeds(item, sources), "stickers": [s.name for s in item.stickers],
            "reactions": [{"emoji": name, "count": count} for name, count in totals.items()]}


def history(channel_id, items):
    sources = []
    return Event("history", {"channel": channel_id, "messages": [message(m, sources) for m in items]},
                 tuple(sources))


def new_message(item):
    sources = []
    return Event("message", message(item, sources), tuple(sources))


def raw_event(name, raw):
    channel = str(raw.channel_id)
    if name == "raw_message_edit":
        # Discord sends the full message on every update, including late link-preview unfurls
        # (Tenor/Giphy), which arrive without an edit timestamp.
        item, sources = raw.message, []
        return Event("edit", {"id": str(raw.message_id), "channel": channel,
                              "content": content(item), "edited": item.edited_at is not None,
                              "attachments": attachments(item, sources), "embeds": embeds(item, sources)},
                     tuple(sources))
    if name in ("raw_message_delete", "raw_bulk_message_delete"):
        ids = raw.message_ids if name == "raw_bulk_message_delete" else [raw.message_id]
        return Event("delete", {"channel": channel, "ids": [str(id_) for id_ in ids]})
    payload = {"channel": channel, "message": str(raw.message_id),
               "emoji": None if name == "raw_reaction_clear" else emoji_name(raw.emoji)}
    if name in ("raw_reaction_clear", "raw_reaction_clear_emoji"):
        return Event("reaction_clear", payload)
    return Event("reaction_delta", {**payload, "delta": 1 if name == "raw_reaction_add" else -1})
