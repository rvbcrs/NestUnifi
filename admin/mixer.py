"""Put up to four cameras side by side in one picture, with their sound in one track. With one camera, put its sound
beside its own picture.

The media server runs this while someone watches a mix or a recorder reads a camera.
"""
import argparse
import base64
import json
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # MediaMTX runs this script with -I.
from camera_events import motion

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


def join(camera, sound, source):
    """The ffmpeg for one camera: its picture as it is, and its sound or silence in a form UniFi Protect accepts.

    Picture and sound come from one source, so they share a clock. Two sources each count from their own first packet,
    which put them up to half a second apart. When the sound falls silent, the picture waits for it half a second."""
    return ["ffmpeg", "-nostdin", "-loglevel", "error", "-rtsp_transport", "tcp", "-analyzeduration", "0",
            "-i", source + camera + (SOUND if sound else VIDEO), *([] if sound else SILENCE),
            "-map", "0:v", "-c:v", "copy", "-copyinkf:v", "-map", "0:a" if sound else "1:a", *AAC, *([] if sound else ["-shortest"]),
            "-max_interleave_delta", "500000", *PUBLISH, source + camera]


def command(target, videos, sounds, source, doorbell=None):
    """The ffmpeg for one mix. `videos` has an entry per tile: a path, or None for a camera without a picture
    now, whose tile stays black."""
    switching = doorbell is not None and videos[doorbell] is not None
    args = ["ffmpeg", "-stdin" if switching else "-nostdin", "-loglevel", "error"]
    shown = [path for path in videos if path]
    for path in shown:
        # Every source counts time from its first packet. Opening them without a look ahead keeps those moments
        # together, so no camera runs behind the others. A camera with sound gives both on the path of its sound.
        args += ["-rtsp_transport", "tcp", "-analyzeduration", "0", "-i",
                 source + path + (SOUND if path + SOUND in sounds else VIDEO)]
    if not sounds:
        args += SILENCE

    def fit(width, height):
        return (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")

    graph, used = [], 0
    for tile, path in enumerate(videos):
        if path:
            picture = f"[{used}:v]fps={RATE},"
            if tile == doorbell:
                graph.append(picture + "split[tile][bell]")
                graph.append("[bell]" + fit(2 * WIDTH, 2 * HEIGHT) + "[closeup]")
                picture = "[tile]"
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
        graph.append("".join("[%d:a]" % i for i, path in enumerate(shown) if path + SOUND in sounds)
                     + "amix=inputs=%d:duration=shortest:normalize=0[a]" % len(sounds))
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


def main(target, cameras, doorbell=None, address=None):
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
    if cameras == [target]:
        args = join(target, bool(sounds), source)
    else:
        args = command(target, videos, sounds, source, doorbell)
    mix = subprocess.Popen(args, stdin=subprocess.PIPE) if switching else subprocess.Popen(args)
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: mix.terminate())
    checks, focused, until = 0, False, 0
    next_check = time.monotonic() + 30
    while True:
        try:
            return mix.wait(timeout=0.5 if switching else 30)
        except subprocess.TimeoutExpired:
            pass
        if switching:
            # Keep the last deadline through a brief listener outage. A second ring extends it.
            until = max(until, chime_end(address))
            active = time.time() < until
            if active != focused:
                try:
                    mix.stdin.write(f"cstreamselect@view -1 map {int(active)}\n".encode())
                    mix.stdin.flush()
                except BrokenPipeError:
                    return mix.wait()
                focused = active
            if time.monotonic() < next_check:
                continue
            next_check = time.monotonic() + 30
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
    options = parser.parse_args()
    tile, address = options.doorbell or (None, None)
    sys.exit(main(options.target, options.cameras, int(tile) if tile is not None else None, address))
