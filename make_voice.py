"""Records every one of Iris's lines with your Voicebox voice, into the voice folder.

Open Voicebox, then run:   python make_voice.py
With several voices:       python make_voice.py --voice "Iris"
Safe to stop and run again: lines that already have a clip are skipped.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

from companion import LINES, clip_path


def request(url, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as response:
        return response.read()


def all_lines():
    """Every line once. Lines with a task or website name change each time, so they are left out."""
    return list(dict.fromkeys(line for group in LINES.values() for line in group if "{" not in line))


def pick_voice(profiles, wanted):
    matches = [p for p in profiles if p["name"].lower() == wanted.lower()] if wanted else profiles
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(p["name"] for p in profiles) or "none"
    sys.exit(f'Choose a voice with --voice "name". Voices in Voicebox: {names}')


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--voice", help="name of the voice profile in Voicebox")
    args.add_argument("--engine", help="Voicebox engine, if the default is not the one you want")
    args.add_argument("--url", default="http://127.0.0.1:17493")
    args.add_argument("--limit", type=int, help="only make this many, to try the voice out")
    opts = args.parse_args()

    try:
        profiles = json.loads(request(opts.url + "/profiles"))
    except (urllib.error.URLError, OSError) as error:
        sys.exit(f"Cannot reach Voicebox at {opts.url}. Is the app open? ({error})")
    voice = pick_voice(profiles, opts.voice)

    todo = [line for line in all_lines() if not os.path.exists(clip_path(line))][:opts.limit]
    print(f"{len(todo)} lines to record with {voice['name']}")
    failed = 0
    for number, line in enumerate(todo, 1):
        body = {"profile_id": voice["id"], "text": line, "language": voice.get("language") or "en"}
        if opts.engine:
            body["engine"] = opts.engine
        try:
            audio = request(opts.url + "/generate/stream", body)
        except (urllib.error.URLError, OSError) as error:
            detail = error.read().decode("utf-8", "replace") if isinstance(error, urllib.error.HTTPError) else error
            print(f"  {number}/{len(todo)} failed: {detail}")
            failed += 1
            if failed >= 3:
                sys.exit("Three failures in a row, so I stopped. Check Voicebox, then run this again.")
            continue
        failed = 0
        path = clip_path(line)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as f:  # a half-written clip must not count as done
            f.write(audio)
        os.replace(path + ".part", path)
        print(f"  {number}/{len(todo)} {line[:60]}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # an old console cannot print every character
    main()
