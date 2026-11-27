"""TOML configuration with defaults, plus XDG paths."""
import copy
import os
import re
import tomllib

APP = "award-hunter"


def _xdg(var, fallback):
    return os.path.join(os.environ.get(var) or os.path.expanduser(fallback), APP)


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", "~/.config")
STATE_DIR = _xdg("XDG_STATE_HOME", "~/.local/state")
CACHE_DIR = _xdg("XDG_CACHE_HOME", "~/.cache")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.toml")
WSJTX_INI = os.path.expanduser("~/.config/WSJT-X.ini")

DEFAULTS = {
    "station": {"call": "", "grid": ""},
    "wsjtx": {"listen": "239.255.0.1:2237", "interface": "", "log_dir": "~/.local/share/WSJT-X",
              "alltxt": True},
    "adif": {"paths": []},
    "highlight": {"enabled": True, "lotw_bg": "#0D47A1", "lotw_fg": "#FFFFFF", "other_bg": "#90CAF9",
                  "other_fg": "#000000",
                  # Picked to stay clear of WSJT-X's own decode colors (CQ green, CQ-zone amber, DXCC magenta).
                  # Each kind has a dark shade for recent LoTW users and a light one for everyone else.
                  "alert_bg": "#FF0000", "alert_fg": "#FFFFFF",      # alert calls: WSJT-X Enable Tx red
                  "watch_bg": "#00695C", "watch_fg": "#FFFFFF",      # watch list: deep teal
                  "watch_other_bg": "#80CBC4", "watch_other_fg": "#000000",
                  "new_bg": "#E65100", "new_fg": "#FFFFFF",          # new for an award: deep orange
                  "new_other_bg": "#FFAB91", "new_other_fg": "#000000",
                  "slot_bg": "#8D6E63", "slot_fg": "#FFFFFF",        # new band slot: brown / tan
                  "slot_other_bg": "#D7CCC8", "slot_other_fg": "#000000",
                  "lotw_days": 183, "resend_seconds": 300},
    "notify": {"desktop": True, "ntfy_url": "", "ntfy_token_file": "", "cooldown_seconds": 900,
               "on_needed": True, "on_bandtip": True},
    "bandtips": {"enabled": True, "interval_seconds": 600, "modes": ["FT8", "FT4"]},
    "data": {"refresh_days": 7, "states_tsv": "", "lotw_csv": "",
             "fcc_url": "https://data.fcc.gov/download/pub/uls/complete/l_amat.zip",
             "lotw_url": "https://lotw.arrl.org/lotw-user-activity.csv", "auto_refresh": True},
    "web": {"bind": "127.0.0.1", "port": 8073, "token_file": ""},
    "awards": {"america250": {"enabled": True}, "was": {"enabled": False, "since": "1900-01-01"},
               "grids": {"enabled": False, "watch": []},
               "dxcc": {"enabled": False, "confirmed_file": "", "mode_file": ""},
               "watch": {"enabled": True, "file": ""},
               "alerts": {"enabled": False, "file": "", "exclude_files": []},
               "lotw_was": {"enabled": False, "mode_file": ""}, "waz": {"enabled": False, "mode_file": ""},
               "wpx": {"enabled": False, "mode_file": ""}, "vucc": {"enabled": False, "mode_file": ""}},
    "lotw": {"confirmed_file": ""},     # default: <state dir>/lotw-confirmed.json
}

TEMPLATE = """# award-hunter configuration. Every setting is optional; see DESIGN.md section 2.

[station]
call = "{call}"
grid = "{grid}"

[wsjtx]
# In WSJT-X: Settings > Reporting > UDP Server = 239.255.0.1, port 2237,
# Outgoing interfaces = loopback. GridTracker can listen on the same group.
listen = "239.255.0.1:2237"

[highlight]
lotw_bg = "#0D47A1"   # recent LoTW user
lotw_fg = "#FFFFFF"
other_bg = "#90CAF9"  # not a recent LoTW user
other_fg = "#000000"

[notify]
desktop = true
ntfy_url = ""          # e.g. "https://ntfy.sh/your-secret-topic"
ntfy_token_file = ""   # optional file with a bearer token

[bandtips]
enabled = true
interval_seconds = 600

[web]
bind = "127.0.0.1"
port = 8073

[awards.america250]
enabled = true

[awards.was]
enabled = false

[awards.grids]
enabled = false
watch = []

[awards.dxcc]
enabled = false        # new entities; import LoTW confirmations in the page for band slots

[awards.watch]
enabled = true         # callsigns you add in the page are always highlighted (deep teal)

[awards.alerts]
enabled = false        # calls from a CALLS="..." env file (e.g. a push-alert list), in red
file = ""
exclude_files = []     # files whose first column lists calls to leave out

# These count LoTW confirmations you import in the page (LoTW confirmations card).
[awards.lotw_was]
enabled = false

[awards.waz]
enabled = false

[awards.wpx]
enabled = false

[awards.vucc]
enabled = false        # 6 m and up, per band
"""


def _merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def wsjtx_ini(path=WSJTX_INI):
    """MyCall / MyGrid from WSJT-X's settings file, if present."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return out
    for key, name in (("MyCall", "call"), ("MyGrid", "grid")):
        m = re.search(rf"^{key}=(\S+)", text, re.M)
        if m:
            out[name] = m.group(1).upper()
    return out


def load(path=None):
    cfg = copy.deepcopy(DEFAULTS)
    path = path or CONFIG_FILE
    if os.path.exists(path):
        with open(path, "rb") as fh:
            _merge(cfg, tomllib.load(fh))
    ini = wsjtx_ini()
    source = {}
    for k in ("call", "grid"):
        source[k] = "config" if cfg["station"][k] else ("wsjtx" if ini.get(k) else "")
        if not cfg["station"][k]:
            cfg["station"][k] = ini.get(k, "")
    cfg["station"]["call"] = cfg["station"]["call"].upper()
    cfg["station"]["grid"] = cfg["station"]["grid"].upper()[:4]
    cfg["_station_default"] = dict(cfg["station"])
    cfg["_station_source"] = source
    cfg["wsjtx"]["log_dir"] = os.path.expanduser(cfg["wsjtx"]["log_dir"])
    cfg["bandtips"]["interval_seconds"] = max(300, int(cfg["bandtips"]["interval_seconds"]))
    cfg["_path"] = path
    return cfg


def write_template(path=None):
    path = path or CONFIG_FILE
    if os.path.exists(path):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ini = wsjtx_ini()
    with open(path, "w") as fh:
        fh.write(TEMPLATE.format(call=ini.get("call", ""), grid=ini.get("grid", "")[:4]))
    return True


CALL_SETTING_RE = re.compile(r"^(?:[A-Z0-9]{1,4}/)?[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](?:/[A-Z0-9]{1,4})?$")
GRID_SETTING_RE = re.compile(r"^[A-R]{2}[0-9]{2}(?:[A-X]{2})?$")


def clean_station(call, grid):
    """Validate a callsign and Maidenhead grid typed in the UI; returns (CALL, GRID4)."""
    call, grid = (call or "").strip().upper(), (grid or "").strip().upper()
    if not CALL_SETTING_RE.match(call):
        raise ValueError(f"{call or '(empty)'} doesn't look like a callsign")
    if not GRID_SETTING_RE.match(grid):
        raise ValueError(f"{grid or '(empty)'} isn't a grid square (e.g. EM48 or EM48ab)")
    return call, grid[:4]


def parse_hostport(s, default_port=2237):
    host, _, port = s.rpartition(":")
    if not host:
        return s, default_port
    return host, int(port)
