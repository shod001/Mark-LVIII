"""
Talk to a microcontroller over a serial port (Arduino, ESP32, Pico).

WHY THIS IS IN AN ASSISTANT
    The agentic part of this project is only interesting if it can leave the
    screen. A serial bridge turns a spoken sentence into a physical action —
    a light, a motor, a sensor reading — with no cloud service in between.

OPTIONAL DEPENDENCY
    pyserial is the only requirement and it is imported inside the call, so an
    install without it loses exactly this plugin and nothing else. The tool
    says which package is missing instead of failing silently.

SAFETY
    It only opens the port the user names, sends the bytes the user asks for,
    and closes it again. It does not scan for devices to write to.
"""
import time

PLUGIN = {
    "name": "hardware_bridge",
    "description": (
        "List serial ports or send a line of text to a microcontroller "
        "(Arduino, ESP32, Pico) over USB serial. Use for hardware projects: "
        "'turn on the LED', 'send 90 to the servo', 'read the sensor'. The "
        "user must have flashed a sketch that understands the command."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "description": "list | send | read"},
            "port": {"type": "STRING",
                     "description": "Serial port, e.g. COM3 or /dev/ttyACM0"},
            "baud": {"type": "NUMBER", "description": "Baud rate (default 9600)"},
            "message": {"type": "STRING",
                        "description": "Line to send, e.g. 'LED:ON'"},
        },
        "required": ["action"],
    },
}


def _serial():
    try:
        import serial
        return serial
    except Exception:
        return None


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        serial = _serial()
        if serial is None:
            return ("Hardware control needs pyserial. Install it with "
                    "'pip install pyserial'.")
        action = str(parameters.get("action") or "list").strip().lower()
        baud = int(float(parameters.get("baud") or 9600))

        if action == "list":
            from serial.tools import list_ports
            ports = list(list_ports.comports())
            if not ports:
                return "No serial ports found."
            return "Serial ports: " + ", ".join(
                f"{p.device} ({p.description})" for p in ports[:10]) + "."

        port = str(parameters.get("port") or "").strip()
        if not port:
            return "Which serial port should I use?"

        if action == "read":
            with serial.Serial(port, baud, timeout=2) as link:
                time.sleep(0.2)
                data = link.readline().decode("utf-8", "replace").strip()
            return f"Read from {port}: {data or '(nothing)'}"

        message = str(parameters.get("message") or "").strip()
        if not message:
            return "There is no command to send."
        with serial.Serial(port, baud, timeout=2) as link:
            time.sleep(0.2)
            link.write((message + "\n").encode("utf-8"))
        return f"Sent '{message}' to {port}."
    except Exception as e:
        return f"The hardware bridge failed: {type(e).__name__}: {e}"
