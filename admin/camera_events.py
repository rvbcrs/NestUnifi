"""Read the event state of a camera through its private loopback listener."""
import http.client
import json


def camera_call(address, method="GET", path="/trigger/motion"):
    """Ask a camera's private listener. Gives the status and the body, or None when it does not answer."""
    conn = http.client.HTTPConnection(address, 80, timeout=0.5)
    try:
        conn.request(method, path)
        response = conn.getresponse()
        return response.status, response.read(2048)
    except (OSError, http.client.HTTPException):
        return None, b""
    finally:
        conn.close()


def motion(address):
    """What the camera itself knows: its motion, the latest detection of each kind and who listens. None without events."""
    if not address:
        return None
    status, raw = camera_call(address)
    try:
        answer = json.loads(raw) if status == 200 else None
    except ValueError:
        return None
    return answer if isinstance(answer, dict) else None
