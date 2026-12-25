"""Put up to four cameras side by side in one picture, with their sound in one track. With one camera, put its sound
beside its own picture.

The media server runs this while someone watches a mix or a recorder reads a camera.
"""
import argparse
import base64
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # MediaMTX runs this script with -I.
from camera_events import camera_call, motion

MEDIA = "/media-config/mediamtx.yml"
USER = "nestunifi-mixer"  # The media server user that reads the cameras and publishes the mix.
# The bridge publishes a camera on two paths: its picture alone, and its picture with its sound in Opus. These follow the
# camera's own path to name them. The own path is what a recorder reads, with AAC.
VIDEO, SOUND = "-video", "-audio"
AAC = ["-c:a", "aac", "-b:a", "96k", "-ac", "2"]  # What the camera server announces, so every stream has to have it.
# By itself ffmpeg saves up to 0.7 s of sound for one packet. The media server goes by the moment of arrival, so the
# sound then plays that much beside the picture.
PUBLISH = ["-muxdelay", "0", "-f", "rtsp", "-rtsp_transport", "tcp"]
SILENCE = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
SOURCE = "rtsp://%s:%s@127.0.0.1:8554/"
WIDTH, HEIGHT, RATE = 640, 360, 15  # One tile. A row holds two.
FOCUS_SECONDS = 20
# When there is sound: this many dB above what is usual at that camera, and at least this loud. Sound from a distance is
# soft and every microphone hums differently, so the owner chooses between these for each camera.
LEVELS = {"off": None, "low": (18, -35), "normal": (12, -45), "high": (6, -55)}
LEVEL = "lavfi.astats.Overall.RMS_level"
BADGES = Path(__file__).resolve().parent / "assets"
FULL_RATE = 30  # Of one camera whose picture is encoded again to put the badges in.


def describe(path, username, password, timeout=6):
    """Ask the media server for a path as this user: 200 with a publisher, 404 without, 401 when refused."""
    basic = base64.b64encode((username + ":" + password).encode()).decode()
    query = (f"DESCRIBE rtsp://mediamtx:8554/{path} RTSP/1.0\r\nCSeq: 1\r\n"
             f"Accept: application/sdp\r\nAuthorization: Basic {basic}\r\n\r\n")
    with socket.create_connection(("127.0.0.1", 8554), timeout=timeout) as conn:
        conn.sendall(query.encode())
        with conn.makefile("rb") as response:
            return int(response.readline(256).split()[1])


def size(tiles, automatic=False):
    return 2 * WIDTH, 2 * HEIGHT if automatic else (tiles + 1) // 2 * HEIGHT


def fit(width, height):
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")


def metered(source, name, pipe):
    """Pass a sound on as [name] and write how loud it is to this pipe, twice a second."""
    return (f"{source}asplit[{name}][ear{pipe}];[ear{pipe}]asetnsamples=n=24000,"
            "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
            f"ametadata=mode=print:key={LEVEL}:file='pipe\\:{pipe}':direct=1,anullsink")


def badged(source, name, tile, height):
    """Put the badges for motion and sound in the upper right corner of a picture. They stay hidden until show()."""
    side = max(28, height // 32 * 2)
    gap = side // 3
    return [f"movie={BADGES}/badge-{kind}.png,scale={side}:{side}[{kind}{tile}]" for kind in ("motion", "sound")] + [
        f"{source}[motion{tile}]overlay@motion{tile}=W-w-{gap}:{gap}:enable=0[half{tile}]",
        f"[half{tile}][sound{tile}]overlay@sound{tile}=W-2*w-{2 * gap}:{gap}:enable=0{name}"]


def join(camera, sound, source, pipe=None, icons=None):
    """The ffmpeg for one camera: its picture as it is, and its sound or silence in a form UniFi Protect accepts.

    Picture and sound come from one source, so they share a clock. Two sources each count from their own first packet,
    which put them up to half a second apart. When the sound falls silent, the picture waits for it half a second.

    `pipe` gets the loudness. `icons` is the size of the picture when the badges go in, which means encoding it again."""
    graph, picture, audio = [], "0:v", "0:a" if sound else "1:a"
    if pipe is not None:
        graph.append(metered("[0:a]", "a", pipe))
        audio = "[a]"
    if icons:
        graph += [f"[0:v]fps={FULL_RATE},{fit(*icons)}[plain]", *badged("[plain]", "[v]", 0, icons[1])]
        picture = "[v]"
    encoder = ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
               "-g", str(2 * FULL_RATE), "-b:v", "4000k", "-maxrate", "4000k", "-bufsize", "8000k"]
    return ["ffmpeg", "-stdin" if icons else "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp", "-analyzeduration", "0",
            "-i", source + camera + (SOUND if sound else VIDEO), *([] if sound else SILENCE),
            *(["-filter_complex", ";".join(graph)] if graph else []),
            "-map", picture, *(encoder if icons else ["-c:v", "copy", "-copyinkf:v"]),
            "-map", audio, *AAC, *([] if sound else ["-shortest"]),
            "-max_interleave_delta", "500000", *PUBLISH, source + camera]


def command(target, videos, sounds, source, doorbell=None, pipes=None, icons=()):
    """The ffmpeg for one mix. `videos` has an entry per tile: a path, or None for a camera without a picture
    now, whose tile stays black. `pipes` names the pipe for the loudness of a sound, `icons` the tiles with badges."""
    pipes = pipes or {}
    switching = doorbell is not None and videos[doorbell] is not None
    args = ["ffmpeg", "-stdin" if switching or icons else "-nostdin", "-loglevel", "error"]
    shown = [path for path in videos if path]
    for path in shown:
        # Every source counts time from its first packet. Opening them without a look ahead keeps those moments
        # together, so no camera runs behind the others. A camera with sound gives both on the path of its sound.
        args += ["-rtsp_transport", "tcp", "-analyzeduration", "0", "-i",
                 source + path + (SOUND if path + SOUND in sounds else VIDEO)]
    if not sounds:
        args += SILENCE

    graph, used = [], 0
    for tile, path in enumerate(videos):
        if path:
            picture = f"[{used}:v]fps={RATE},"
            if tile == doorbell:
                graph.append(picture + "split[tile][bell]")
                graph.append("[bell]" + fit(2 * WIDTH, 2 * HEIGHT) + "[closeup]")
                picture = "[tile]"
            if tile in icons:
                graph += [picture + fit(WIDTH, HEIGHT) + f"[plain{tile}]", *badged(f"[plain{tile}]", f"[v{tile}]", tile, HEIGHT)]
            else:
                graph.append(picture + fit(WIDTH, HEIGHT) + f"[v{tile}]")
            used += 1
        else:
            graph.append("color=black:size=%dx%d:rate=%d[v%d]" % (WIDTH, HEIGHT, RATE, tile))
    grid = "".join("[v%d]" % tile for tile in range(len(videos))) + "xstack=inputs=%d:layout=%s:fill=black:shortest=1" % (
        len(videos), "|".join("%d_%d" % (tile % 2 * WIDTH, tile // 2 * HEIGHT) for tile in range(len(videos))))
    if doorbell is not None and len(videos) == 2:
        grid += f",pad={2 * WIDTH}:{2 * HEIGHT}:0:(oh-ih)/2"
    graph.append(grid + ("[grid]" if switching else "[v]"))
    if switching:
        graph.append("[grid][closeup]streamselect@view=inputs=2:map=0[v]")
    args += ["-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
             "-g", str(2 * RATE), "-b:v", "1500k", "-maxrate", "1500k", "-bufsize", "3000k"]
    if sounds:
        heard = []
        for i, path in enumerate(shown):
            if path + SOUND in pipes:
                graph.append(metered(f"[{i}:a]", f"a{i}", pipes[path + SOUND]))
                heard.append(f"[a{i}]")
            elif path + SOUND in sounds:
                heard.append(f"[{i}:a]")
        graph.append("".join(heard) + "amix=inputs=%d:duration=shortest:normalize=0[a]" % len(sounds))
        args += ["-map", "[a]", *AAC]
    else:
        args += ["-map", "%d:a" % used, *AAC]
    # A source that ends, ends the mix. Whoever watches asks for it again, and that starts it with what there is then.
    return args + ["-filter_complex", ";".join(graph), "-shortest", *PUBLISH, source + target]


def chime_end(address):
    stamp = ((motion(address) or {}).get("detected") or {}).get("chime")
    if not stamp:
        return 0
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() + FOCUS_SECONDS
    except (ValueError, TypeError, AttributeError, OverflowError):
        return 0


class Ear:
    """Tells a sound from the usual noise at a camera, which it keeps learning from the last two minutes. What goes on
    longer than that, such as a fan, becomes the usual noise."""

    def __init__(self, level):
        self.rise, self.least = LEVELS[level]
        self.heard = deque(maxlen=240)

    def hears(self, loudness):
        if not loudness > -90:  # Complete silence measures as minus infinity, or as no number at all.
            loudness = -90.0
        usual = sorted(self.heard)[len(self.heard) // 10] if len(self.heard) >= 10 else None
        self.heard.append(loudness)
        return usual is not None and loudness >= self.least and loudness - usual >= self.rise


def listen(pipe, address, level):
    """Read the loudness ffmpeg measures and tell the camera's private listener about every sound."""
    ear, told = Ear(level), -9.0
    with open(pipe) as lines:
        for line in lines:
            name, _, value = line.strip().partition("=")
            if name == LEVEL and ear.hears(float(value)) and time.monotonic() - told >= 2:
                told = time.monotonic()
                camera_call(address, "POST", "/trigger/event?kind=sound")


def show(watched, shown, again):
    """The orders that make the badges follow what the cameras see and hear. `shown` keeps what they are now."""
    orders = ""
    for tile, (address, _) in watched.items():
        now = motion(address)
        if now is None:  # The listener starts over when a camera's settings change. Leave the badges until it is back.
            continue
        for kind, seen in (("motion", now.get("active")), ("sound", now.get("sound"))):
            seen = bool(seen)
            if shown.get((kind, tile), False) != seen or (again and seen):
                orders += "coverlay@%s%d -1 enable %d\n" % (kind, tile, seen)
                shown[kind, tile] = seen
    return orders


def main(target, cameras, doorbell=None, address=None, watched=None, icons=None):
    """`watched` holds, for each tile whose camera has a private listener, its address and how well to listen."""
    watched = watched or {}
    with open(MEDIA) as f:
        password = next(user["pass"] for user in json.load(f)["authInternalUsers"] if user.get("user") == USER)

    def live(path):
        try:
            return describe(path, USER, password, timeout=3) == 200
        except (OSError, ValueError, IndexError):
            return False
    videos = [path if live(path + VIDEO) else None for path in cameras]
    if not any(videos):
        return 1
    sounds = [path + SOUND for path in videos if path and live(path + SOUND)]
    absent = [path + VIDEO for path, video in zip(cameras, videos) if not video]
    silent = [path + SOUND for path in videos if path and path + SOUND not in sounds]
    switching = doorbell is not None and videos[doorbell] is not None
    source = SOURCE % (USER, password)
    watched = {tile: camera for tile, camera in watched.items() if videos[tile]}
    ears = {cameras[tile] + SOUND: (*os.pipe(), *camera) for tile, camera in watched.items()
            if cameras[tile] + SOUND in sounds and LEVELS[camera[1]]}
    pipes = {path: ear[1] for path, ear in ears.items()}
    if cameras == [target]:
        args = join(target, bool(sounds), source, pipes.get(target + SOUND), icons if watched else None)
    else:
        args = command(target, videos, sounds, source, doorbell, pipes, watched if icons else ())
    badges = bool(icons and watched)
    options = dict({"stdin": subprocess.PIPE} if switching or badges else {}, **({"pass_fds": list(pipes.values())} if pipes else {}))
    mix = subprocess.Popen(args, **options)
    for heard, written, *camera in ears.values():
        os.close(written)
        threading.Thread(target=listen, args=(heard, *camera), daemon=True).start()
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: mix.terminate())
    checks, focused, until, shown, again = 0, False, 0, {}, False
    next_check = time.monotonic() + 30
    while True:
        try:
            return mix.wait(timeout=0.5 if switching or badges else 30)
        except subprocess.TimeoutExpired:
            pass
        if switching or badges:
            orders = ""
            if switching:
                # Keep the last deadline through a brief listener outage. A second ring extends it.
                until = max(until, chime_end(address))
                active = time.time() < until
                if active != focused:
                    orders = f"cstreamselect@view -1 map {int(active)}\n"
                    focused = active
            if badges:
                # When Google changes the size of a picture, ffmpeg builds its filters anew, with the badges hidden.
                orders += show(watched, shown, again)
                again = False
            if orders:
                try:
                    mix.stdin.write(orders.encode())
                    mix.stdin.flush()
                except BrokenPipeError:
                    return mix.wait()
            if time.monotonic() < next_check:
                continue
            next_check, again = time.monotonic() + 30, True
        checks += 1
        # A camera that is back gets its tile by starting over. Its sound can come a moment after its picture,
        # so that is looked for during the first two minutes only: many cameras never have any.
        if any(live(path) for path in absent + (silent if checks <= 4 else [])):
            mix.terminate()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("cameras", nargs="+")
    parser.add_argument("--doorbell", nargs=2, metavar=("TILE", "ADDRESS"))
    parser.add_argument("--watch", nargs=3, action="append", default=[], metavar=("TILE", "ADDRESS", "LEVEL"))
    parser.add_argument("--icons", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"))
    options = parser.parse_args()
    tile, address = options.doorbell or (None, None)
    sys.exit(main(options.target, options.cameras, int(tile) if tile is not None else None, address,
                  {int(number): camera for number, *camera in options.watch}, options.icons))
