"""Lightweight built-in local HTTP server for campaign gallery, novel, atlas, and battlemap."""
from datetime import datetime, timezone
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import socket
from urllib.parse import unquote, urlparse
import webbrowser

from .store import ROOT

ALLOWED_PREFIXES = ('web', 'maps', 'assets')


def _safe_rel(raw_path: str) -> tuple[Path | None, bool]:
    """Map URL path to safe relative path under allowed public prefixes; returns (rel_path, is_dir_hint)."""
    parsed = urlparse(raw_path).path
    is_dir_hint = parsed.endswith('/')
    clean = unquote(parsed).lstrip('/')
    if not clean:
        return Path('web/index.html'), False
    parts = [p for p in Path(clean).parts if p not in ('', '.')]
    if not parts or any(p == '..' or p.startswith('.') for p in parts):
        return None, is_dir_hint
    if parts[0] not in ALLOWED_PREFIXES:
        return None, is_dir_hint
    return Path(*parts), is_dir_hint


def _dir_entries_json(directory: Path) -> bytes:
    rows = []
    if directory.is_dir():
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            if entry.name.startswith('.'):
                continue
            st = entry.stat()
            mod = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
            rows.append({'name': entry.name, 'is_dir': entry.is_dir(), 'mod_time': mod})
    return json.dumps(rows, ensure_ascii=False).encode('utf-8')


class CampaignHandler(SimpleHTTPRequestHandler):
    """Static + Caddy-compatible JSON directory listing handler scoped to web/, maps/, and assets/."""

    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        '.dd2vtt': 'application/json; charset=utf-8',
        '.json': 'application/json; charset=utf-8',
        '.webp': 'image/webp',
        '.svg': 'image/svg+xml',
        '.md': 'text/markdown; charset=utf-8',
    }

    def __init__(self, *args, campaign_root: Path, **kwargs):
        self.campaign_root = Path(campaign_root).resolve()
        super().__init__(*args, directory=str(self.campaign_root), **kwargs)

    def log_message(self, format, *args):  # noqa: A002
        return

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def _resolve_target(self) -> tuple[Path | None, Path | None, bool]:
        rel, is_dir_hint = _safe_rel(self.path)
        if rel is None:
            return None, None, is_dir_hint
        target = (self.campaign_root / rel).resolve()
        if target != self.campaign_root and self.campaign_root not in target.parents:
            return None, None, is_dir_hint
        return rel, target, is_dir_hint

    def _wants_json(self) -> bool:
        return 'application/json' in (self.headers.get('Accept') or '').lower()

    def do_GET(self):
        rel, target, is_dir_hint = self._resolve_target()
        if rel is None or target is None:
            self.send_error(HTTPStatus.FORBIDDEN, 'Forbidden')
            return

        # Missing /assets/ or /web/novel/ in fresh campaigns still returns [] for JSON directory fetches.
        if self._wants_json() and (target.is_dir() or (not target.exists() and (is_dir_hint or rel in (Path('assets'), Path('web/novel'))))):
            payload = _dir_entries_json(target)
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if target.is_dir():
            index = target / 'index.html'
            if index.is_file():
                target = index
            else:
                self.send_error(HTTPStatus.NOT_FOUND, 'Not Found')
                return

        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, 'Not Found')
            return

        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = self.extensions_map.get(target.suffix.lower(), 'application/octet-stream')
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def create_server(root: Path | None = None, *, host: str = '127.0.0.1', port: int = 8765) -> ThreadingHTTPServer:
    """Create a local companion HTTP server for the campaign directory."""
    base = Path(root or ROOT).resolve()
    if not ((base / 'web').is_dir() or (base / 'maps').is_dir() or (base / 'campaign.yaml').is_file()):
        raise SystemExit(f'No campaign web/maps files found in {base}. Run inside a campaign directory or run `campaign init` first.')
    handler = partial(CampaignHandler, campaign_root=base)
    return ThreadingHTTPServer((host, port), handler)


def _lan_ip() -> str | None:
    """Best-effort local LAN IPv4 address without sending outbound traffic."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(('10.255.255.255', 1))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith('127.'):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith('127.'):
            return ip
    except OSError:
        pass
    return None


def run(args) -> str:
    server = create_server(host=args.host, port=args.port)
    actual_port = server.server_address[1]
    wildcard = args.host in ('0.0.0.0', '::', '')
    display_host = '127.0.0.1' if wildcard else args.host
    url = f'http://{display_host}:{actual_port}/'
    print(f'Serving campaign companion UI at {url} (Ctrl+C to stop)', flush=True)
    print(f'  Gallery:   {url}', flush=True)
    print(f'  Atlas:     {url}maps/atlas.html', flush=True)
    print(f'  Battlemap: {url}maps/battle.html', flush=True)
    if wildcard:
        lan = _lan_ip()
        if lan:
            print(f'  LAN / Mobile: http://{lan}:{actual_port}/', flush=True)
    if not getattr(args, 'no_open', False):
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return f'Stopped server ({url})'
