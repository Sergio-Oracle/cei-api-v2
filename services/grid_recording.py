"""Enregistrement « grille » : tous les flux d'un groupe (surveillant) ou de la salle (enseignant / responsable)
dans UNE vidéo en mosaïque, au lieu d'un fichier par étudiant.

Principe : LiveKit Egress « RoomComposite » avec un modèle personnalisé (custom_base_url) = la page statique
`/egress-grid.html` du site, qui ne montre QUE les étudiants demandés (position fixe, nom et heure incrustés).
La configuration de la grille voyage dans le paramètre `layout` (JSON base64url, relu par la page).

Au-delà de GRID_REC_MAX_TILES étudiants, l'ensemble est découpé en plusieurs fichiers (grille 1/N, 2/N…) pour que
chaque visage reste lisible et que le serveur d'enregistrement tienne. Chaque grille « caméras » enregistre aussi le son
des étudiants de la grille ; les « écrans » sont dans des grilles à part (sans son).
"""
import base64
import json
import math
import os
import urllib.error
import urllib.request as urlreq

DEFAULT_MAX_TILES = 25          # choix de l'utilisateur : grille 5×5
MIN_TILES, MAX_TILES = 4, 36
START_TIMEOUT = 45              # secondes : démarrage d'une grille (chargement du modèle + abonnement aux flux)
START_PARALLEL = 4              # grilles démarrées en même temps


def max_tiles():
    try:
        v = int(os.environ.get('GRID_REC_MAX_TILES', DEFAULT_MAX_TILES))
    except ValueError:
        v = DEFAULT_MAX_TILES
    return max(MIN_TILES, min(MAX_TILES, v))


def template_url():
    """URL publique du modèle, jointe par le Chrome de l'egress (APP_URL = URL publique de CETTE instance)."""
    base = (os.environ.get('GRID_REC_TEMPLATE_URL') or '').strip()
    if base:
        return base
    return os.environ.get('APP_URL', '').rstrip('/') + '/egress-grid.html'


def split_parts(students, size=None):
    """Découpe équilibrée : 30 étudiants avec size=25 → 2 grilles de 15 (plutôt que 25 + 5)."""
    size = size or max_tiles()
    students = list(students)
    if not students:
        return []
    n_parts = math.ceil(len(students) / size)
    base, extra = divmod(len(students), n_parts)
    parts, i = [], 0
    for k in range(n_parts):
        take = base + (1 if k < extra else 0)
        parts.append(students[i:i + take])
        i += take
    return parts


def encode_layout(kind, title, part, total, students, ws_url=''):
    """students : [(identité LiveKit, nom affiché), …] → chaîne base64url lue par egress-grid.html."""
    cfg = {'k': 'screen' if kind == 'screen' else 'cam', 't': title, 'i': part, 'n': total,
           's': [[i, n] for i, n in students]}
    if ws_url:
        cfg['u'] = ws_url       # URL PUBLIQUE de LiveKit (wss://…) : voir egress-grid.html (le ws://127.0.0.1 de l'egress y est bloqué)
    raw = json.dumps(cfg, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return base64.urlsafe_b64encode(raw).decode('ascii').rstrip('=')


def decode_layout(s):
    s += '=' * (-len(s) % 4)
    return json.loads(base64.urlsafe_b64decode(s.encode('ascii')).decode('utf-8'))


def _env_int(name, default, lo, hi):
    try:
        v = int(os.environ.get(name, default))
    except ValueError:
        v = default
    return max(lo, min(hi, v))


def encoding_options(kind):
    """Réglages d'encodage (compression) : le débit est un PLAFOND, une scène immobile consomme bien moins.
    Caméras : 10 i/s, plafond 1 500 kb/s (≈ 0,7 Go/h au pire, avant l'optimisation hors ligne scripts/compress_recordings.py).
    Écrans : contenu quasi fixe (texte) → 5 i/s, plafond 600 kb/s. Son : AAC 40 kb/s à 32 kHz (voix intelligibles).
    H.264 « High » (≈ 10 % plus efficace que « Main », lisible partout). Réglable par GRID_REC_CAM_KBPS / _SCREEN_KBPS / _CAM_FPS / _SCREEN_FPS."""
    screen = kind == 'screen'
    return {
        'width': 1920, 'height': 1080, 'depth': 24,
        'framerate': _env_int('GRID_REC_SCREEN_FPS' if screen else 'GRID_REC_CAM_FPS', 5 if screen else 10, 1, 30),
        'video_codec': 'H264_HIGH',
        'video_bitrate': _env_int('GRID_REC_SCREEN_KBPS' if screen else 'GRID_REC_CAM_KBPS', 600 if screen else 1500, 200, 6000),
        'key_frame_interval': 5,
        'audio_codec': 'AAC', 'audio_bitrate': 40, 'audio_frequency': 32000,
    }


def individual_encoding_options():
    """Compression de l'enregistrement INDIVIDUEL d'un étudiant (StartTrackCompositeEgress). Sans réglage, LiveKit applique son profil
    par défaut (720p, 30 i/s, ≈ 3 Mb/s, soit ≈ 1,3 Go par heure). Ici : 480p, 10 i/s, plafond 500 kb/s (une scène immobile consomme
    bien moins), H.264 High, son AAC 40 kb/s à 32 kHz (voix intelligibles). Réglable par IND_REC_KBPS / IND_REC_FPS."""
    return {
        'width': 854, 'height': 480, 'depth': 24,
        'framerate': _env_int('IND_REC_FPS', 10, 1, 30),
        'video_codec': 'H264_HIGH',
        'video_bitrate': _env_int('IND_REC_KBPS', 500, 150, 3000),
        'key_frame_interval': 5,
        'audio_codec': 'AAC', 'audio_bitrate': 40, 'audio_frequency': 32000,
    }


def build_request(room_name, filepath, layout, s3_cfg, with_audio, kind='cam'):
    """Corps JSON de StartRoomCompositeEgress."""
    return {
        'room_name': room_name,
        'layout': layout,
        'custom_base_url': template_url(),
        'audio_only': False,
        'advanced': encoding_options(kind),
        'file_outputs': [{'filepath': filepath, 's3': s3_cfg}],
        # Les grilles « écrans » n'ont pas de son : on ne mixe pas 25 micros dans un fichier d'écrans.
        **({} if with_audio else {'video_only': True}),
    }


def _start_one(lk_http, headers, room_name, kind, idx, total, chunk, base_dir, ts, s3_cfg, title, prefix, ws_url):
    label = 'cam' if kind == 'cam' else 'ecran'
    path = f'{base_dir}/{prefix}-{label}-p{idx:02d}sur{total:02d}-{ts}.mp4'
    body = build_request(room_name, path, encode_layout(kind, title, idx, total, chunk, ws_url), s3_cfg or {},
                         with_audio=(kind == 'cam'), kind=kind)
    try:
        # StartRoomCompositeEgress ne répond qu'une fois la page-modèle chargée, connectée à la salle et prête
        # (signal START_RECORDING) : plusieurs secondes, d'où le délai large.
        req = urlreq.Request(f'{lk_http}/twirp/livekit.Egress/StartRoomCompositeEgress',
                             data=json.dumps(body).encode(), headers=headers)
        with urlreq.urlopen(req, timeout=START_TIMEOUT) as resp:
            eid = json.loads(resp.read()).get('egress_id')
        if not eid:
            raise RuntimeError('egress_id absent')
        return ({'kind': kind, 'part': idx, 'parts': total, 'students': len(chunk), 'path': path, 'egress_id': eid}, None)
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get('msg', '')
        except Exception:
            detail = ''
        return (None, {'kind': kind, 'part': idx, 'error': detail or f'HTTP {e.code}',
                       'capacity': e.code in (429, 503) or 'cpu' in detail.lower() or 'resource' in detail.lower()})
    except Exception as e:
        return (None, {'kind': kind, 'part': idx, 'error': str(e), 'capacity': False})


def start_grids(lk_http, headers, room_name, base_dir, ts, students, with_screen=True, s3_cfg=None, title='Grille',
                prefix='grille', ws_url=''):
    """Démarre les grilles (quelques-unes en parallèle). students : [(identité, nom)] triés.
    Retourne (egress_ids, fichiers, erreurs). Un échec d'une grille n'empêche pas les autres ; `erreurs` dit lesquelles
    et pourquoi (capacité, service)."""
    from concurrent.futures import ThreadPoolExecutor
    parts = split_parts(students)
    total = len(parts)
    jobs = [(kind, idx, chunk) for kind in (['cam'] + (['screen'] if with_screen else []))
            for idx, chunk in enumerate(parts, start=1)]
    if not jobs:
        return [], [], []
    with ThreadPoolExecutor(max_workers=min(START_PARALLEL, len(jobs))) as pool:
        results = list(pool.map(lambda j: _start_one(lk_http, headers, room_name, j[0], j[1], total, j[2], base_dir,
                                                     ts, s3_cfg, title, prefix, ws_url), jobs))
    files = [f for f, _ in results if f]
    errors = [e for _, e in results if e]
    return [f['egress_id'] for f in files], files, errors


def stop_all(lk_http, headers, egress_ids):
    """Arrête les enregistrements ; retourne le nombre d'arrêts acceptés."""
    stopped = 0
    for eid in egress_ids:
        if not eid:
            continue
        try:
            req = urlreq.Request(f'{lk_http}/twirp/livekit.Egress/StopEgress',
                                 data=json.dumps({'egress_id': eid}).encode(), headers=headers)
            with urlreq.urlopen(req, timeout=8):
                stopped += 1
        except Exception:
            pass
    return stopped
