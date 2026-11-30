"""OpenAI-compatible mock endpoint for streaming checks.

    python tests/mock_llm.py --port 8999 [--reject-stream]

Replies are streamed word by word (40 ms apart) so a correct client sees
many frames over time instead of one lump. Behaviour is steered by the
message text:

  TRUNCATE   first call answers with finish_reason="length", the follow-up
             (auto-continue) call answers "stop" — exercises auto-continue
  NOPREFIX   omits the leading "[Name]:" RP prefix

--reject-stream answers 400 to any request carrying stream=true, which is
what an older OpenAI-compatible server does; the client must fall back to a
plain request rather than break.
"""
import argparse
import asyncio
import json
import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
import uvicorn

REPLY = (
    "The afternoon light stretched across the floor as she set the cup down "
    "and waited, fingers folded, watching the door as if the answer might "
    "walk through it at any moment now, unhurried and entirely uninvited"
)
CONTINUED = ", and that is exactly how the rest of it went"
TRUNCATED = REPLY[: len(REPLY) // 2]
# Long enough that any sane per-style token budget cuts it mid-sentence,
# and punctuated so the client has sentence boundaries to trim back to
LONG_REPLY = " ".join([REPLY + "." for _ in range(13)])
# Past even the non-biting ceiling (~1080 words ≈ 1500 tokens): only a runaway
# like this may be cut by the style budget
HUGE_REPLY = " ".join([REPLY + "." for _ in range(30)])

# Same assumption the client's mock math uses (the real one now sets a
# headroom ceiling, so the mock just needs a stable tok/word ratio)
TOKENS_PER_WORD = 1.4

# Canned lorebook-generation replies (matched on the caller's system prompt)
DISTILL_FACTS = "the old jetty key stayed with her\nshe never locks the blue drawer"
LOREBOOK_GEN_JSON = (
    '{"entries": [{"key": ["x"], "comment": "short key", '
    '"content": "must be dropped - key under three characters"}, '
    '{"key": ["old jetty", "blue drawer"], "keysecondary": [], '
    '"comment": "Jetty key", "content": "The old jetty key has stayed with '
    'her since the fire. It opens the blue drawer upstairs, which she never '
    'locks but never opens either."}]}'
)
# Texting style: only returned when the system prompt carries the texting
# directive (so this canned reply IS the proof the prompt reached us).
BURST_REPLY = (
    "omw just left the office\n"
    "···\n"
    "got ur message\n"
    "···\n"
    "the blue drawer again??"
)
# Phone-text protocol: returned only when the system prompt carries the
# rule (so this canned reply IS the proof it reached the wire) and the
# scenario asks for texts with the TEXTS marker.
def reply_with_texts(speaker):
    """Narration + two text lines — the phone-text protocol format.

    Uses the speaker's FIRST token, the natural short form: field
    evidence shows the model writes `Lisa:` for the card "Lisa
    Surihani", and the extraction accepts both."""
    short = (speaker or "Name").split()[0]
    return (
        f"I don't look up from the pan, but I'm smiling.\n"
        f"{short}: do you want the rest of the sambal or not\n"
        f"I slide the plate across the counter without a word.\n"
        f"{short}: answer me when your hands are free"
    )
# Packed multi-sender reply (PACKED marker): three chats, two senders —
# one reply the client must render as three bubbles across two threads
PACKED_REPLY = (
    "Lisa: eh wait for me\n"
    "Farah: ok hurry\n"
    "Lisa: coming"
)
WORDS_PER_FRAME = 2
FRAME_DELAY = float(os.environ.get("MOCK_FRAME_DELAY", "0.04"))
REJECT_STREAM = False


def speaker_from(messages) -> str:
    """Pull the character name the prompt declares, if any."""
    for m in messages:
        content = m.get("content") or ""
        match = re.search(r"--- (.+?) ---", content) or re.search(r"=== YOU ARE (.+?) ===", content)
        if match:
            return match.group(1).strip()
    return "Ramlee"


def is_roleplay(messages) -> bool:
    return any("CHARACTERS IN THIS SCENE" in (m.get("content") or "") for m in messages)


def last_user_text(messages) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return m.get("content") or ""
    return ""


app = FastAPI()


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()

    if body.get("stream") and REJECT_STREAM:
        return JSONResponse(
            {"error": {"message": "Unknown parameter: 'stream'", "type": "invalid_request_error",
                       "param": "stream", "code": "unknown_parameter"}},
            status_code=400,
        )

    messages = body.get("messages", [])
    # Lorebook generation calls are keyed on their system prompt: canned
    # replies, plain (no [Name]: prefix — the payload is JSON/facts).
    system_text = (messages[0].get("content") or "") if messages else ""
    reply = finish = None
    plain = False
    if "lorebook (World Info) entries for a roleplay character" in system_text:
        reply, finish, plain = LOREBOOK_GEN_JSON, "stop", True
    elif "distill story facts" in system_text:
        reply, finish, plain = DISTILL_FACTS, "stop", True
    elif "scene captioner" in system_text and "NAMELEAK" in (messages[-1].get("content") or ""):
        # NAMELEAK: the model ignores the no-names rule and names the
        # character anyway — the app must strip it before the image model
        reply, finish, plain = "Nadia, a young woman, sits by the window", "stop", True
    elif "scene captioner" in system_text:
        # captioner probe: report whether the POV camera block reached us —
        # the returned caption IS the wire evidence
        _user_all = "\n".join((mm.get("content") or "") for mm in messages if mm.get("role") == "user")
        _pov = "POV-OK" if "Camera (fixed): first-person POV" in _user_all else "POV-NO"
        _habit = "HABIT-OK" if "usual look:" in _user_all else "HABIT-NO"
        # the ceiling reads "the NNNN-token ceiling" (rule 10)
        _cap = system_text.split("-token ceiling")[0].split()[-1] if "-token ceiling" in system_text else "?"
        # prompt style: tags mode swaps the opening contract
        _style = "TAGS" if "comma-separated tags, not descriptive prose" in system_text else "PROSE"
        # prose output is three paragraphs (subject / setting / camera+style)
        _paras = "PARAS-3" if "three paragraphs" in system_text else "PARAS-1"
        reply, finish, plain = f"{_pov} {_habit} TOKENS-{_cap} STYLE-{_style} {_paras}", "stop", True
    elif "Texting mode" in system_text:
        # PACKED: the model shoves several senders' chats into one reply —
        # the client must still split them into per-sender bubbles
        if "PACKED" in last_user_text(messages):
            reply, finish, plain = PACKED_REPLY, "stop", True
        else:
            reply, finish, plain = BURST_REPLY, "stop", True


    user_text = last_user_text(messages)
    last = messages[-1] if messages else {}
    # Continuation = auto-continue (partial reply re-appended as assistant)
    # or the /continue route (directive as the final user turn)
    is_continuation = (last.get("role") == "assistant"
                       or "Continue your previous message" in (last.get("content") or ""))

    if reply is not None:
        pass  # canned (lorebook generation)
    elif is_continuation:
        reply, finish = CONTINUED, "stop"
    elif "TRUNCATE" in user_text:
        reply, finish = TRUNCATED, "length"
    elif "SCENE" in user_text:
        # multi-speaker spoken dialogue packed in one reply (Razif's sample)
        sp = speaker_from(messages)
        reply, finish = (
            f"{REPLY}\n\n"
            'Lisa: "Half gone. Blame your daughter."\n\n'
            'Farah: "Blame Aqil! He ate like three!"\n\n'
            'Aqil, mouth full: "Worth it."\n\n'
            f"{REPLY}"), "stop"
    elif "RESTATED" in user_text:
        # same speaker re-states its header mid-reply — the documented
        # parse hazard (a fresh-reply twin of the continuation case)
        sp = speaker_from(messages)
        reply, finish = f"{REPLY}\n[{sp}]: {REPLY}", "stop"
    elif "TWOSPEAKER" in user_text:
        # a genuinely different speaker's block after the first
        sp = speaker_from(messages)
        other = "Lisa" if sp.split()[0] != "Lisa" else "Farah"
        reply, finish = f"{REPLY}\n[{other}]: {REPLY}", "stop"
    elif "HUGEREPLY" in user_text:
        reply, finish = HUGE_REPLY, "stop"
    elif "LONGREPLY" in user_text:
        reply, finish = LONG_REPLY, "stop"
    elif "Write this reply as " in user_text:
        # Directed identity note reached the wire. Attribute to the NAME IN
        # THE NOTE (not the system prompt) — if the note never arrived this
        # branch doesn't fire at all, so the reply shape proves delivery.
        nm = re.search(r"Write this reply as (.+?) —", user_text)
        name = (nm.group(1).strip() if nm else "Name")
        # the marking = aimed history turns arrive UNLABELED (plain prose);
        # labeled `[Name]:` turns are other characters
        marked = any((mm.get("content") or "").strip()
                     and not (mm.get("content") or "").lstrip().startswith("[")
                     for mm in messages if mm.get("role") == "assistant")
        reply = f"{name}: noted\n{name}: {'history-marked' if marked else 'history-UNMARKED'}"
        reply, finish, plain = reply, "stop", True
    elif "PHONE TEXTS" in system_text and "TEXTS" in user_text:
        reply, finish, plain = reply_with_texts(speaker_from(messages)), "stop", True
    elif "last message was a text" in user_text and "This reply stays" in user_text:
        # BOTH notes on the final turn — the contradiction regression
        reply, finish, plain = "NOTES_CONFLICT", "stop", True
    elif "The user's last message was a text" in user_text:
        # the per-reply reminder rode the final user message — answer in kind
        reply, finish, plain = reply_with_texts(speaker_from(messages)), "stop", True
    else:
        reply, finish = REPLY, "stop"

    prefix = ""
    if not plain and is_roleplay(messages) and "NOPREFIX" not in user_text:
        prefix = f"[{speaker_from(messages)}]: "

    full = prefix + reply
    max_tokens = body.get("max_tokens") or 4096

    # Honour max_tokens like a real server: stop mid-reply when the budget
    # runs out, so the client's response-style cap is actually exercised.
    max_words = max(1, int(max_tokens / TOKENS_PER_WORD))
    words = full.split(" ")
    if len(words) > max_words:
        full = " ".join(words[:max_words])
        finish = "length"

    if not body.get("stream"):
        return {
            "id": "chatcmpl-mock", "object": "chat.completion", "created": 1, "model": body.get("model", "mock"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": full},
                         "finish_reason": finish}],
            "usage": {"prompt_tokens": 12, "completion_tokens": len(full.split()),
                      "total_tokens": 12 + len(full.split())},
        }

    async def event_stream():
        words = full.split(" ")
        chunks = [words[i:i + WORDS_PER_FRAME] for i in range(0, len(words), WORDS_PER_FRAME)]
        for i, group in enumerate(chunks):
            text = (" " if i else "") + " ".join(group)
            is_last = i == len(chunks) - 1
            frame = {
                "id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": 1,
                "model": body.get("model", "mock"),
                "choices": [{"index": 0, "delta": {"content": text},
                             "finish_reason": finish if is_last else None}],
            }
            yield f"data: {json_dumps(frame)}\n\n"
            await asyncio_sleep(FRAME_DELAY)
        if (body.get("stream_options") or {}).get("include_usage"):
            yield ("data: " + json_dumps({
                "id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": 1,
                "model": body.get("model", "mock"), "choices": [],
                "usage": {"prompt_tokens": 12, "completion_tokens": len(full.split()),
                          "total_tokens": 12 + len(full.split())},
            }) + "\n\n")
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


def json_dumps(obj) -> str:
    return json.dumps(obj)


async def asyncio_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def main() -> None:
    global REJECT_STREAM
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8999)
    parser.add_argument("--reject-stream", action="store_true")
    args = parser.parse_args()
    REJECT_STREAM = args.reject_stream
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="error")


if __name__ == "__main__":
    main()
