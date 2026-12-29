#!/usr/bin/env python
"""Enregistrement vidéo des étudiants (bouton REC) — logique des trois routes, serveur LiveKit SIMULÉ.
REC Groupe / REC Salle = vidéos en GRILLE (RoomComposite + modèle /egress-grid.html) ; REC individuel = une piste.
Incident du 03/11/2026 (examen 149) : « service d'enregistrement momentanément indisponible » ; en cherchant
la cause on a aussi trouvé qu'un étudiant sans micro actif n'était pas enregistré par room_recording.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_enregistrement.py   (crée puis supprime ses propres données)"""
import sys, uuid, json, socket, io, urllib.error
sys.path.insert(0, '.')
from unittest import mock
from app import app
from models import *
from routes.exams import get_session
from auth_paseto import create_access_token
from datetime import datetime, timedelta

s = get_session(); sfx = uuid.uuid4().hex[:6]; now = datetime.utcnow(); c = app.test_client()
ids = {'users': [], 'exams': []}
RES = []
def chk(n, ok, d=''):
    RES.append(bool(ok)); print(('  ✔ ' if ok else '  ✘ ') + n + (f'  — {d}' if d and not ok else ''))
def H(u): return {'Authorization': 'Bearer ' + create_access_token(u.id, u.role.value, u.email)}

class Resp:
    def __init__(self, body): self._b = json.dumps(body).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False

class LK:
    """Faux serveur LiveKit : programmable par scénario, mémorise les corps de requête."""
    def __init__(self): self.reset()
    def reset(self, participants=None, list_error=None, start_error=None, capacity_after=None):
        self.participants = participants or []; self.list_error = list_error; self.start_error = start_error; self.calls = []; self.n = 0; self.list_grants = []; self.active = {}; self.stopped = []; self.grids = []; self.capacity_after = capacity_after
    def __call__(self, req, timeout=None, **kw):
        url = req.full_url; body = json.loads(req.data or b'{}')
        self.calls.append((url.rsplit('/', 1)[-1], body))
        if url.endswith('ListParticipants'):   # LiveKit refuse (401) de lister sans roomAdmin : le faux serveur fait pareil
            import jwt as _jwt
            grant = _jwt.decode(req.get_header('Authorization').split(' ', 1)[1], options={'verify_signature': False}).get('video', {})
            self.list_grants.append(grant)
            if not grant.get('roomAdmin'): raise urllib.error.HTTPError(url, 401, 'permissions denied', {}, None)
        if url.endswith('ListParticipants'):
            if self.list_error: raise self.list_error
            return Resp({'participants': self.participants})
        if url.endswith('StartTrackCompositeEgress'):
            if self.start_error: raise self.start_error
            self.n += 1; eid = f'EG_test{self.n}'
            self.active[eid] = {'egress_id': eid, 'status': 'EGRESS_ACTIVE', 'track_composite': {'file_outputs': body.get('file_outputs', [])}}
            return Resp({'egress_id': eid})
        if url.endswith('StartRoomCompositeEgress'):
            if self.start_error: raise self.start_error
            if self.capacity_after is not None and len(self.active) >= self.capacity_after:
                raise urllib.error.HTTPError(url, 429, 'resource exhausted', {}, io.BytesIO(b'{"msg":"not enough CPU"}'))
            self.n += 1; eid = f'EG_grid{self.n}'; self.grids.append(body)
            self.active[eid] = {'egress_id': eid, 'status': 'EGRESS_ACTIVE', 'room_composite': {'file_outputs': body.get('file_outputs', [])}}
            return Resp({'egress_id': eid})
        if url.endswith('StopEgress'):
            self.stopped.append(body.get('egress_id')); self.active.pop(body.get('egress_id'), None); return Resp({})
        if url.endswith('ListEgress'): return Resp({'items': list(self.active.values())})
        raise AssertionError('appel inattendu ' + url)
    def starts(self): return [b for n, b in self.calls if n == 'StartTrackCompositeEgress']

lk = LK()
def part(sid, video=True, audio=False, muted_cam=False, screen=False):
    t = []
    if screen: t.append({'sid': 'TR_S', 'type': 'VIDEO', 'source': 'SCREEN_SHARE', 'muted': False})
    if video: t.append({'sid': 'TR_V', 'type': 'VIDEO', 'source': 'CAMERA', 'muted': muted_cam})
    if audio: t.append({'sid': 'TR_A', 'type': 'AUDIO', 'source': 'MICROPHONE', 'muted': False})
    return {'identity': f'student-{sid}', 'tracks': t}

try:
    adm = s.query(User).filter(User.role == UserRole.ADMIN).first()
    stu = User(email=f'zz_rec_{sfx}@test.local', full_name='ZZ rec', role=UserRole.STUDENT, is_active=True, password_hash='x')
    s.add(stu); s.commit(); ids['users'].append(stu.id)
    subj = s.query(Subject).first()
    e = OnlineExam(subject_id=subj.id, title='TEST enregistrement', duration_minutes=60, start_time=now - timedelta(minutes=5),
                   end_time=now + timedelta(minutes=55), status=ExamStatus.ACTIVE, created_by_id=adm.id)
    s.add(e); s.commit(); ids['exams'].append(e.id); eid = e.id
    a = ExamAttempt(exam_id=eid, student_id=stu.id, status=AttemptStatus.IN_PROGRESS, started_at=now); s.add(a); s.commit(); aid = a.id
    sid = stu.id
    G = f'/api/online_exams/{eid}/group_recording'; R = f'/api/online_exams/{eid}/room_recording'; I = f'/api/exam_attempts/{aid}/recording'
    with mock.patch('urllib.request.urlopen', lk):
        from services import grid_recording as G_
        def paths(): return [g['file_outputs'][0]['filepath'] for g in lk.grids]
        print('Enregistrement du groupe en grille (group_recording)')
        lk.reset(); r = c.post(G, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk('démarrage : 200, une grille caméras + une grille écrans', r.status_code == 200 and j.get('grids') == 2 and len(lk.grids) == 2, (r.status_code, j))
        chk('  aucun enregistrement par piste (plus un fichier par étudiant)', not lk.starts())
        chk('  fichiers rangés dans grille-proctor-<surveillant>/grille-cam|ecran-p01sur01', len(paths()) == 2 and all('/grille-proctor-' in x and 'p01sur01' in x for x in paths()) and any('grille-cam-' in x for x in paths()) and any('grille-ecran-' in x for x in paths()), paths())
        cam = next((g for g in lk.grids if 'grille-cam-' in g['file_outputs'][0]['filepath']), {}); scr = next((g for g in lk.grids if 'grille-ecran-' in g['file_outputs'][0]['filepath']), {})
        chk('  modèle personnalisé /egress-grid.html', str(cam.get('custom_base_url', '')).endswith('/egress-grid.html'), cam.get('custom_base_url'))
        cfg = G_.decode_layout(cam.get('layout', '')) if cam else {}
        chk("  la configuration porte l'étudiant (identité + nom) et le type caméra", cfg.get('k') == 'cam' and cfg.get('s') == [[f'student-{sid}', 'ZZ rec']], cfg)
        chk("  adresse PUBLIQUE de LiveKit dans la configuration (le ws://127.0.0.1 de l'egress y est bloqué par Chrome)", cfg.get('u', '').startswith(('wss://', 'ws://')) and '127.0.0.1' not in cfg.get('u', ''), cfg.get('u'))
        chk('  grille écrans : type écran, sans son ; grille caméras : avec son', G_.decode_layout(scr['layout']).get('k') == 'screen' and scr.get('video_only') is True and not cam.get('video_only'))
        chk('  réglages de compression (caméras 10 i/s 1500 kb/s, écrans 5 i/s 600 kb/s, H.264 High)', cam.get('advanced', {}).get('framerate') == 10 and cam['advanced'].get('video_codec') == 'H264_HIGH' and cam['advanced'].get('video_bitrate') == 1500 and scr['advanced'].get('framerate') == 5 and scr['advanced'].get('video_bitrate') == 600)
        eids = j.get('all_egress_ids', [])
        r = c.post(G, headers=H(adm), json={'action': 'stop', 'egress_id': j.get('egress_id')}); chk('arrêt avec « multi: » : tout est arrêté', r.status_code == 200 and (r.get_json() or {}).get('stopped') == 2 and not lk.active, (r.status_code, r.get_json(), list(lk.active)))
        lk.reset(); r = c.post(G, headers=H(adm), json={'action': 'start', 'with_screen': False}); chk('sans les écrans : une seule grille', r.status_code == 200 and len(lk.grids) == 1 and 'grille-cam-' in paths()[0], (r.status_code, paths()))
        lk.reset(start_error=urllib.error.URLError('timed out')); r = c.post(G, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk("service en panne : 503 + message exact", r.status_code == 503 and 'momentanément indisponible' in j.get('error', ''), (r.status_code, j))
        lk.reset(capacity_after=0); r = c.post(G, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk("capacité atteinte (egress sans CPU) : 503 + message de capacité", r.status_code == 503 and 'capacité' in j.get('error', ''), (r.status_code, j))
        lk.reset(capacity_after=1); r = c.post(G, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk("capacité pour une seule des deux grilles : succès PARTIEL signalé (pas d'échec muet)", r.status_code == 200 and j.get('partial') is True and j.get('grids') == 1 and j.get('errors') == 1, (r.status_code, j))

        print("Arrêt / état sans liste d'identifiants (rechargement de la page)")
        lk.reset(); c.post(G, headers=H(adm), json={'action': 'start'})
        lk.active['EG_autre'] = {'egress_id': 'EG_autre', 'status': 'EGRESS_ACTIVE', 'room_composite': {'file_outputs': [{'filepath': f'recordings/exam-{eid}/grille-proctor-987654/grille-cam-p01sur01-20261104.mp4'}]}}   # grille d'un AUTRE surveillant
        lk.active['EG_salle'] = {'egress_id': 'EG_salle', 'status': 'EGRESS_ACTIVE', 'room_composite': {'file_outputs': [{'filepath': f'recordings/exam-{eid}/grille-salle/grille-cam-p01sur01-20261104.mp4'}]}}      # REC Salle de l'enseignant
        r = c.post(G, headers=H(adm), json={'action': 'status'}); j = r.get_json() or {}
        chk("état : « en cours » avec ses 2 grilles seulement", j.get('recording') is True and j.get('grids') == 2, (r.status_code, j))
        r = c.post(G, headers=H(adm), json={'action': 'stop', 'egress_id': None}); j = r.get_json() or {}
        chk("arrêt sans liste : les 2 grilles du groupe sont arrêtées", r.status_code == 200 and j.get('stopped') == 2, (r.status_code, j, lk.stopped))
        chk("  la grille d'un autre groupe et celle de la salle ne sont PAS touchées", set(lk.active) == {'EG_autre', 'EG_salle'}, list(lk.active))
        r = c.post(G, headers=H(adm), json={'action': 'status'}); chk("état après arrêt : plus d'enregistrement", (r.get_json() or {}).get('recording') is False)
        a.status = AttemptStatus.SUBMITTED; s.commit()
        lk.reset(); r = c.post(G, headers=H(adm), json={'action': 'start'}); chk("copie déjà rendue : démarrage refusé (400)", r.status_code == 400, (r.status_code, r.get_json()))
        lk.reset(); lk.active['EG_x'] = {'egress_id': 'EG_x', 'status': 'EGRESS_ACTIVE', 'room_composite': {'file_outputs': [{'filepath': f'recordings/exam-{eid}/grille-proctor-{adm.id}/grille-cam-p01sur01-1.mp4'}]}}
        r = c.post(G, headers=H(adm), json={'action': 'stop'}); chk("MAIS l'arrêt reste possible quand tous ont rendu leur copie", r.status_code == 200 and (r.get_json() or {}).get('stopped') == 1, (r.status_code, r.get_json()))
        a.status = AttemptStatus.IN_PROGRESS; s.commit()

        print('Découpage en plusieurs grilles')
        sp = G_.split_parts([(f'student-{i}', f'N{i}') for i in range(30)], 25); chk('30 étudiants / 25 par grille : 2 grilles équilibrées (15 + 15)', [len(x) for x in sp] == [15, 15], [len(x) for x in sp])
        sp = G_.split_parts([(f'student-{i}', f'N{i}') for i in range(25)], 25); chk('25 étudiants : une seule grille 5×5', [len(x) for x in sp] == [25])
        sp = G_.split_parts([(f'student-{i}', f'N{i}') for i in range(500)], 25); chk('500 étudiants : 20 grilles de 25', [len(x) for x in sp] == [25] * 20)
        import os as _os
        extra = []
        for k in range(6):
            u = User(email=f'zz_rec{k}_{sfx}@test.local', full_name=f'ZZ rec {k}', role=UserRole.STUDENT, is_active=True, password_hash='x'); s.add(u); s.commit(); ids['users'].append(u.id); extra.append(u.id)
            s.add(ExamAttempt(exam_id=eid, student_id=u.id, status=AttemptStatus.IN_PROGRESS, started_at=now)); s.commit()
        _os.environ['GRID_REC_MAX_TILES'] = '4'
        try:
            print('Enregistrement de la salle en grille (room_recording) — 7 étudiants, 4 par grille')
            lk.reset(); r = c.post(R, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
            chk('2 parties × (caméras + écrans) = 4 grilles', r.status_code == 200 and j.get('grids') == 4 and j.get('students') == 7, (r.status_code, j))
            chk('  fichiers dans grille-salle, parties 01sur02 et 02sur02', all('/grille-salle/' in x for x in paths()) and any('p01sur02' in x for x in paths()) and any('p02sur02' in x for x in paths()), paths())
            cams = [G_.decode_layout(g['layout']) for g in lk.grids if 'grille-cam-' in g['file_outputs'][0]['filepath']]
            allp = sorted(x[0] for cfg_ in cams for x in cfg_['s'])
            chk('  chaque étudiant est dans UNE grille caméras, et une seule', allp == sorted(set(allp)) and len(allp) == 7, allp)
            r = c.post(R, headers=H(adm), json={'action': 'status'}); j2 = r.get_json() or {}
            chk('  état : en cours, 4 grilles', j2.get('recording') is True and j2.get('grids') == 4, j2)
            r = c.post(R, headers=H(adm), json={'action': 'stop'}); chk('  arrêt sans identifiant (page rechargée) : les 4 grilles arrêtées', r.status_code == 200 and (r.get_json() or {}).get('stopped') == 4 and not lk.active, (r.status_code, r.get_json(), list(lk.active)))
        finally:
            _os.environ.pop('GRID_REC_MAX_TILES', None)
        lk.reset(start_error=socket.timeout('timed out')); r = c.post(R, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk("salle : service en panne : 503 + message exact", r.status_code == 503 and 'momentanément indisponible' in j.get('error', ''), (r.status_code, j))
        for x in s.query(ExamAttempt).filter_by(exam_id=eid).all(): x.status = AttemptStatus.SUBMITTED
        s.commit(); lk.reset(); r = c.post(R, headers=H(adm), json={'action': 'start'}); chk('salle : aucun étudiant en cours : 400', r.status_code == 400, (r.status_code, r.get_json()))
        for x in s.query(ExamAttempt).filter_by(exam_id=eid).all(): x.status = AttemptStatus.IN_PROGRESS
        s.commit()

        print('Enregistrement individuel (bouton REC d\'une tuile)')
        lk.reset([part(sid, audio=True)]); r = c.post(I, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk('démarrage accepté, identifiant mémorisé', r.status_code == 200 and j.get('egress_id') == 'EG_test1', (r.status_code, j))
        s.expire_all(); chk('  current_egress_id enregistré sur la copie', s.get(ExamAttempt, aid).current_egress_id == 'EG_test1')
        st = lk.starts(); adv = (st[-1].get('advanced') if st else None) or {}
        chk('  compression à l\'enregistrement : 480p, 10 i/s, plafond 500 kb/s, H.264', adv.get('height') == 480 and adv.get('framerate') == 10 and adv.get('video_bitrate') == 500 and adv.get('video_codec') == 'H264_HIGH', adv)
        r = c.post(I, headers=H(adm), json={'action': 'stop'}); chk("arrêt sans fournir l'identifiant (lu en base) : accepté", r.status_code == 200, (r.status_code, r.get_json()))
        s.expire_all(); chk('  current_egress_id effacé', s.get(ExamAttempt, aid).current_egress_id is None)
        lk.reset([part(sid)], start_error=socket.timeout('timed out')); r = c.post(I, headers=H(adm), json={'action': 'start'}); j = r.get_json() or {}
        chk('délai dépassé (cas observé à 10 h 41) : 503 + message exact', r.status_code == 503 and 'momentanément indisponible' in j.get('error', ''), (r.status_code, j))
        lk.reset([]); r = c.post(I, headers=H(adm), json={'action': 'start'}); chk("étudiant absent de la salle : 400", r.status_code == 400, (r.status_code, r.get_json()))
finally:
    s.close(); s2 = get_session()
    for i in ids['exams']:
        for x in s2.query(ExamAttempt).filter_by(exam_id=i).all(): s2.delete(x)
        s2.flush(); x = s2.get(OnlineExam, i)
        if x: s2.delete(x)
    s2.flush()
    for uid in ids['users']:
        u = s2.get(User, uid)
        if u: s2.delete(u)
    s2.commit(); print('données de test supprimées')
ok = sum(RES); print(f'\n{ok}/{len(RES)} vérifications réussies'); sys.exit(0 if ok == len(RES) else 1)
