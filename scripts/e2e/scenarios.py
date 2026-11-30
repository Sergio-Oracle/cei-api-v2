"""Répétition générale EN NAVIGATEUR RÉEL — rejoue les défauts du 17/11/2026 et vérifie qu'ils ne reviennent pas.

Lancée par scripts/repetition_navigateur.sh (qui crée puis supprime les comptes). Serveur LOCAL uniquement (jamais la production).
Variables : CEI_E2E_BASE (défaut https://dev-cei.ddns.net), CEI_E2E_CHROME (chemin de Chromium), CEI_E2E_RESOLVE (défaut : dev-cei.ddns.net → 127.0.0.1).
"""
import json, os, sys, time, glob, subprocess, urllib.request
from playwright.sync_api import sync_playwright

ctx = json.load(open(sys.argv[1])); BASE = os.environ.get('CEI_E2E_BASE', 'https://dev-cei.ddns.net'); PW = ctx['pw']
HOST = BASE.split('//')[1].split('/')[0]
CHROME = os.environ.get('CEI_E2E_CHROME') or (sorted(glob.glob('/root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome')) or [None])[-1]
ROOM = f"exam-{ctx['exam']}"
API_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UID = dict(zip(['adm'] + list(ctx['students']), ctx['uids']))
RES = []
PWH = []                      # objet Playwright (pour lancer un second navigateur dans un scénario)
def check(nom, ok, detail=''):
    RES.append((nom, bool(ok))); print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {str(detail)[:1200]}' if detail and not ok else ''), flush=True)

def lk_tracks(room=ROOM):
    """Pistes réellement publiées, vues par le serveur vidéo (API d'administration) : {identité: [TYPE/SOURCE]}."""
    import jwt as J
    from dotenv import dotenv_values
    v = dotenv_values(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '.env'))
    api = v['LIVEKIT_URL'].replace('wss://', 'https://').replace('ws://', 'http://').rstrip('/')
    tok = J.encode({'iss': v['LIVEKIT_API_KEY'], 'exp': int(time.time()) + 60, 'video': {'roomAdmin': True, 'room': room}}, v['LIVEKIT_API_SECRET'], algorithm='HS256')
    req = urllib.request.Request(api + '/twirp/livekit.RoomService/ListParticipants', data=json.dumps({'room': room}).encode(), headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'})
    ps = json.load(urllib.request.urlopen(req, timeout=15)).get('participants', [])
    return {p['identity']: sorted(t.get('type', '?') + ('/' + t.get('source', '') if t.get('source') else '') for t in p.get('tracks', [])) for p in ps}

INIT_BASE = "try{sessionStorage.setItem('cei_vision_mbps',JSON.stringify({v:5,t:Date.now()}))}catch(e){}"
INIT_RTC = """(() => { const O = window.RTCPeerConnection; window.__pcs = [];
  window.RTCPeerConnection = function(...a) { const pc = new O(...a); window.__pcs.push(pc); return pc }; window.RTCPeerConnection.prototype = O.prototype })();
window.__inb = async () => { const o = {audio: 0, video: 0, aStreams: 0, vStreams: 0};
  for (const pc of window.__pcs) { try { (await pc.getStats()).forEach(r => { if (r.type === 'inbound-rtp') { o[r.kind] += r.bytesReceived || 0; o[r.kind === 'audio' ? 'aStreams' : 'vStreams']++ } }) } catch (e) {} } return o }"""
# la PREMIÈRE publication de caméra échoue (cas réel du 17/11 : écran reçu, caméra jamais publiée)
INIT_FAIL_CAM = """(() => { let v, patched = false; window.__failed = 0;
  Object.defineProperty(window, 'LivekitClient', { configurable: true, set(x){ v = x }, get(){
    if (v && !patched && v.LocalParticipant) { patched = true; const P = v.LocalParticipant.prototype, o = P.publishTrack;
      P.publishTrack = function(t, opts){ if (t && t.kind === 'video' && !(opts && opts.name === 'screen') && window.__failed < 1) { window.__failed++; return Promise.reject(new Error('échec simulé')) } return o.call(this, t, opts) } }
    return v } })})();"""

def new_ctx(br, init=(), perms=('camera', 'microphone')):
    c = br.new_context(viewport={'width': 1366, 'height': 900}, ignore_https_errors=True, permissions=list(perms))
    for i in (INIT_BASE, *init): c.add_init_script(i)
    return c.new_page()
def login(pg, email):
    pg.goto(BASE + '/login'); pg.wait_for_timeout(4500)
    pg.fill('input[type=email]', email); pg.fill('input[type=password]', PW); pg.click('button[type=submit]')
    pg.wait_for_url(lambda u: '/login' not in u, timeout=25000)
def start_exam(pg, wait=4000, full=True, exam=None):
    """Ouvre l'examen et clique « Démarrer ». full=True : franchit aussi l'étape d'autorisations (copie affichée) ; full=False : s'arrête avant l'affichage de la copie."""
    pg.goto(f"{BASE}/exam/{exam or ctx['exam']}"); pg.wait_for_timeout(6000)
    labels = ("J'accepte et je démarre", "Autoriser et commencer", "Commencer l'examen", "Continuer", "Commencer")
    for step in range(5 if full else 1):
        clicked = False
        for label in labels[(0 if step == 0 else 1):] if full else labels[:1]:
            b = pg.locator(f'button:has-text("{label}")')
            if b.count() and b.first.is_enabled():
                b.first.click(); clicked = True; pg.wait_for_timeout(wait); break
        if not clicked: break
    return True
text = lambda pg: pg.inner_text('body').replace('\n', ' | ')

def s1_entree_et_reprise(br):
    print('\n== 1. Entrée en examen : rechargements avant l\'affichage de la copie (attente de 7 à 45 min du 17/11) ==')
    pg = new_ctx(br); login(pg, ctx['students']['entree']); start_exam(pg, full=False)
    for k in range(3):
        pg.goto(f"{BASE}/exam/{ctx['exam']}"); pg.wait_for_timeout(5000); t = text(pg)
        check(f"rechargement {k + 1} : aucun code de reprise demandé", 'Reprise de l' not in t and 'code personnel' not in t, t[:120])
        b = pg.locator('button:has-text("J\'accepte et je démarre")')
        if b.count() and b.first.is_enabled(): b.first.click()
        pg.wait_for_timeout(2000)
    pg.goto(f"{BASE}/dashboard/student"); pg.wait_for_timeout(5000); t = text(pg)
    check("tableau de bord : « Votre examen vous attend » avec un seul bouton Reprendre", 'Votre examen vous attend' in t and 'Reprendre' in t, t[:160])
    check("… plus de « Vous avez quitté l'examen » ni de bouton d'appel au surveillant", 'quitté cet examen' not in t and 'Besoin d' not in t)
    pg.context.close()

def s2_camera_et_abonnements(br):
    print('\n== 2. Caméra jamais publiée + abonnements (vignettes noires, surveillants éjectés du 17/11) ==')
    pa = new_ctx(br, (INIT_FAIL_CAM,)); pb = new_ctx(br, (INIT_RTC,)); pc = new_ctx(br, (INIT_RTC,)); pm = new_ctx(br, (INIT_RTC,))
    login(pa, ctx['students']['cam']); start_exam(pa)
    login(pb, ctx['students']['sub1']); start_exam(pb); login(pc, ctx['students']['sub2']); start_exam(pc)
    login(pm, ctx['adm']); pm.goto(f"{BASE}/proctor/monitor/{ctx['exam']}"); pm.wait_for_timeout(12000)
    check("l'échec de publication de la caméra a bien été simulé", pa.evaluate('window.__failed') >= 1)
    ida, ok = f"student-{UID['cam']}", False
    for _ in range(12):
        tr = lk_tracks().get(ida, [])
        if any(t.startswith('VIDEO/CAMERA') for t in tr): ok = True; break
        pa.wait_for_timeout(3000)
    check("la caméra manquante est REPUBLIÉE automatiquement (moins de 36 s)", ok, lk_tracks().get(ida))
    pm.wait_for_timeout(8000)
    w = pm.evaluate("() => [...document.querySelectorAll('video[id^=video-student-]')].map(v => v.videoWidth)")
    check("la tuile du surveillant reçoit l'image de cet étudiant", any(x > 0 for x in w), w)
    ib, ic, im = pb.evaluate('window.__inb()'), pc.evaluate('window.__inb()'), pm.evaluate('window.__inb()')
    check("un étudiant ne reçoit JAMAIS l'audio ni la vidéo d'un autre étudiant (cause de la saturation du serveur vidéo)", ib['aStreams'] == 0 and ib['vStreams'] == 0 and ic['aStreams'] == 0 and ic['vStreams'] == 0, (ib, ic))
    check("le surveillant reçoit les vidéos des tuiles et AUCUN audio d'étudiant", im['vStreams'] >= 1 and im['aStreams'] == 0, im)
    for x in (pa, pb, pc, pm): x.context.close()

def s3_test_technique(br):
    print('\n== 3. Test technique avant l\'examen (caméra qui ne parvient pas au surveillant) ==')
    BAN = ('serveur', 'pare-feu', 'mbit', 'livekit', 'latence')
    p1 = new_ctx(br, perms=('camera', 'microphone', 'notifications')); login(p1, ctx['students']['tt1'])
    p1.goto(BASE + '/test-poste'); p1.wait_for_timeout(3000); p1.click('button:has-text("Lancer le test")')
    p1.wait_for_selector('button:has-text("Tester le partage")', timeout=60000); p1.click('button:has-text("Tester le partage")')
    for _ in range(30):
        p1.wait_for_timeout(2000)
        if p1.locator('text=Résultat enregistré').count(): break
    t = p1.inner_text('main')
    check("poste en règle : « Le résultat est enregistré : votre poste est PRÊT »", 'poste est PRÊT' in t, t[-300:])
    p2 = new_ctx(br, (INIT_FAIL_CAM.replace('window.__failed < 1', 'true'),), perms=('camera', 'microphone', 'notifications')); login(p2, ctx['students']['tt2'])
    p2.goto(BASE + '/test-poste'); p2.wait_for_timeout(3000); p2.click('button:has-text("Lancer le test")')
    p2.wait_for_selector('button:has-text("Tester le partage")', timeout=60000); p2.click('button:has-text("Tester le partage")')
    for _ in range(30):
        p2.wait_for_timeout(2000)
        if p2.locator('text=Résultat enregistré').count(): break
    t2 = p2.inner_text('main')
    check("caméra jamais reçue : « votre poste n'est PAS prêt »", "PAS prêt" in t2, t2[-300:])
    check("le message de l'étudiant ne contient AUCUN terme technique", not any(b in t2.lower() for b in BAN), [b for b in BAN if b in t2.lower()])
    pm = new_ctx(br); login(pm, ctx['adm']); pm.goto(f"{BASE}/proctor/monitor/{ctx['exam']}"); pm.wait_for_timeout(9000)
    try: pm.click('button:has-text("à contacter")'); pm.wait_for_timeout(800)
    except Exception: pass
    tm = pm.inner_text('body')
    check("le surveillant voit « Non prêt » avec une explication en langage simple", 'Non prêt' in tm and "n'arrive pas jusqu'à vous" in tm, tm[:200])
    check("… sans terme technique non plus", not any(b in tm.lower().split('non prêt', 1)[-1][:400] for b in BAN))
    for x in (p1, p2, pm): x.context.close()

def s5_test_poste_sans_connexion(br):
    print("\n== 5. Test du poste SANS connexion (la transmission réelle se vérifie sans compte ; rien n'est enregistré) ==")
    BAN = ('serveur vidéo', 'pare-feu', 'mbit', 'livekit', 'latence', 'techtest')
    pg = new_ctx(br, perms=('camera', 'microphone', 'notifications'))            # AUCUNE connexion : contexte neuf, aucun cookie
    pg.goto(BASE + '/test-poste'); pg.wait_for_timeout(3000)
    check("la page reste accessible sans connexion (aucun renvoi vers /login)", '/login' not in pg.url and '/test-poste' in pg.url, pg.url)
    pg.click('button:has-text("Lancer le test")')
    pg.wait_for_selector('button:has-text("Tester le partage")', timeout=60000); pg.click('button:has-text("Tester le partage")')
    for _ in range(30):
        pg.wait_for_timeout(2000)
        if pg.locator('text=bien transmis').count() or pg.locator('text=pas transmis').count() or pg.locator('text=pas pu démarrer').count(): break
    t = pg.inner_text('main')
    check("partage d'écran accepté sans connexion", "Écran entier partagé" in t, t[-260:])
    check("la transmission réelle est vérifiée SANS compte : « bien transmis »", 'bien transmis' in t and 'Non testé' not in t, t[-300:])
    check("l'étudiant est prévenu que le résultat n'est pas enregistré pour son surveillant", "n'est pas enregistré" in t and 'Se connecter' in t, t[-300:])
    check("aucun terme technique à l'écran", not any(b in t.lower() for b in BAN), [b for b in BAN if b in t.lower()])
    check("on est toujours sur la page (aucun renvoi vers la connexion en cours de test)", '/login' not in pg.url, pg.url)
    pg.context.close()

# Faux pont de l'application CEI Examen : enregistre chaque appel dans window.__ceiCalls ; WhatsApp (logiciel interdit) et le Bloc-notes (autre application) sont « ouverts » tant qu'on ne les ferme pas.
def fake_cei(stubborn=False):
    return """(() => { window.__ceiCalls = []; let wa = true, np = true; const rec = n => window.__ceiCalls.push(n);
  window.ceiClient = { isCEIClient: true,
    info: async () => ({ client: 'CEI', version: '1.9.0', platform: 'win32', vm: false }),
    status: async () => ({ examMode: false, displays: 1, focused: true, kiosk: false, shortcuts: [], vm: false }),
    sign: async () => ({ sig: 'x', version: '1.9.0', platform: 'win32', vm: false }),
    listApps: async () => { rec('listApps'); return { apps: np ? [{ name: 'Notepad' }] : [] } },
    closeApps: async () => { rec('closeApps'); if (%s) return { closed: 0, remaining: [{ name: 'Notepad' }] }; np = false; return { closed: 1, remaining: [] } },
    forbidden: async () => { rec('forbidden'); return { names: wa ? ['WhatsApp'] : [] } },
    stopForbidden: async () => { rec('stopForbidden'); wa = false; return { remaining: [], tried: ['WhatsApp'], helper: true } },
    enterExamMode: async () => { rec('enterExamMode'); return { ok: true } }, leaveExamMode: async () => ({ ok: true }),
    configure: async () => ({ ok: true }), ports: async () => ({ displays: 1, displayNames: [], usb: [] }) }; })();""" % ('true' if stubborn else 'false')

def s6_fermeture_au_clic(br):
    print("\n== 6. L'application CEI Examen ne ferme RIEN avant que l'étudiant veuille composer ==")
    pg = new_ctx(br, (fake_cei(),)); login(pg, ctx['students']['apps1'])
    pg.goto(f"{BASE}/exam/{ctx['exam']}"); pg.wait_for_timeout(11000)          # largement plus que l'ancien intervalle de 3 s : l'ancien code aurait déjà tout fermé
    calls = pg.evaluate('window.__ceiCalls')
    check("écran d'instructions : AUCUN arrêt de logiciel interdit ni fermeture d'application (WhatsApp reste utilisable)", not any(c in calls for c in ('stopForbidden', 'closeApps')), calls)
    check("… et aucune interrogation en boucle de l'application", not any(c in calls for c in ('forbidden', 'listApps', 'enterExamMode')), calls)
    b = pg.locator('button:has-text("J\'accepte et je démarre")')
    check("le bouton « Démarrer » n'est pas bloqué par les applications ouvertes", b.count() and b.first.is_enabled(), text(pg)[:200])
    b.first.click(); pg.wait_for_timeout(9000)
    calls = pg.evaluate('window.__ceiCalls')
    check("AU CLIC sur « Démarrer » : le logiciel interdit est arrêté puis les autres applications sont fermées", 'stopForbidden' in calls and 'closeApps' in calls and calls.index('stopForbidden') < calls.index('closeApps'), calls)
    check("… avant d'entrer en mode examen", 'enterExamMode' in calls and calls.index('closeApps') < calls.index('enterExamMode'), calls)
    pg.context.close()
    pg2 = new_ctx(br, (fake_cei(stubborn=True),)); login(pg2, ctx['students']['apps2'])
    pg2.goto(f"{BASE}/exam/{ctx['exam']}"); pg2.wait_for_timeout(6000)
    pg2.locator('button:has-text("J\'accepte et je démarre")').first.click(); pg2.wait_for_timeout(8000)
    t = text(pg2); calls = pg2.evaluate('window.__ceiCalls')
    check("une application qui refuse de se fermer : l'étudiant le voit et décide (l'examen n'entre pas en mode examen tout seul)", 'Notepad' in t and 'enterExamMode' not in calls, (t[:200], calls))
    pg2.context.close()

# clique, dans la page de surveillance, le bouton `title` de la carte de l'étudiant `name`
CLICK_IN_CARD = """([name, title]) => { const els = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && e.textContent.includes(name));
  for (const el of els) { let p = el; for (let i = 0; i < 10 && p; i++) { const b = p.querySelector('button[title="' + title + '"]'); if (b) { b.click(); return true } p = p.parentElement } } return false }"""

def s8_etudiant_ne_commande_pas_les_autres(br):
    print("\n== 8. Un étudiant ne peut pas commander les autres (message, appel et EXCLUSION diffusés dans la salle d'examen) ==")
    vic = new_ctx(br); login(vic, ctx['students']['dup1']); start_exam(vic); vic.wait_for_timeout(5000)
    atk = new_ctx(br); tok = {}
    def _cap(r):
        if '/livekit_token' in r.url and r.status == 200 and 'token' not in tok:
            try: tok.update(r.json())
            except Exception: pass
    atk.on('response', _cap); errs8 = []
    vic.on('pageerror', lambda e: errs8.append(str(e)[:160]))
    login(atk, ctx['students']['atk1']); start_exam(atk); atk.wait_for_timeout(6000)
    check("l'attaquant (un autre étudiant, même salle) dispose de son jeton de salle", bool(tok.get('token')), tok)
    if not tok.get('token'): return
    atk.evaluate("""async ([ws, tk]) => { const LK = window.LivekitClient; const room = new LK.Room(); await room.connect(ws, tk, {autoSubscribe: false});
        const enc = new TextEncoder();
        for (const m of [{type: 'message', message: 'FAUX MESSAGE ETUDIANT'}, {type: 'warning', message: 'FAUX AVERTISSEMENT'}, {type: 'private_call'}, {type: 'ban'}])
            await room.localParticipant.publishData(enc.encode(JSON.stringify(m)), {reliable: true});
        await new Promise(r => setTimeout(r, 1500)); room.disconnect() }""", [tok['ws_url'], tok['token']])
    vic.wait_for_timeout(8000)
    body = vic.inner_text('body')
    check("la victime ne reçoit pas le faux message", "FAUX MESSAGE" not in body and vic.locator("text=Message de l'Enseignant").count() == 0)
    check("… ni le faux avertissement", "FAUX AVERTISSEMENT" not in body)
    check("… n'est PAS exclue de son examen (« Session terminée »)", vic.locator("text=Session terminée").count() == 0 and 'Vous avez été exclu' not in body)
    check("… et son examen reste utilisable (la copie est toujours affichée)", vic.locator('button:has-text("Soumettre"), button:has-text("Terminer")').count() > 0 or 'Question' in body, body[:120])
    check("aucune exception de page chez la victime", not errs8, errs8[:2])

def _events(uid, types):
    """Nombre d'événements du journal de surveillance de l'étudiant, par type (lecture directe de la base locale, via le Python du projet)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    code = ("import os,json,sys; from dotenv import dotenv_values; import psycopg2; v=dotenv_values('.env'); c=psycopg2.connect(v['DATABASE_URL']); k=c.cursor(); "
            "k.execute('select l.event_type, count(*) from exam_activity_logs l join exam_attempts a on a.id=l.attempt_id where a.student_id=%s and a.exam_id=%s and l.event_type=any(%s) group by 1', (int(sys.argv[1]), int(sys.argv[2]), sys.argv[3].split(','))); print(json.dumps(dict(k.fetchall())))")
    out = subprocess.run([os.path.join(root, '.venv-base/bin/python'), '-c', code, str(uid), str(ctx['exam']), ','.join(types)], cwd=root, capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout.strip().splitlines()[-1])

def s9_interruption_breve_du_focus(br):
    print("\n== 9. « Masquer » dans la barre de partage d'écran : une interruption brève du focus n'est plus prise pour une fuite ==")
    st = new_ctx(br); errs9 = []; st.on('pageerror', lambda e: errs9.append(str(e)[:160]))
    login(st, ctx['students']['blip1']); start_exam(st); st.wait_for_timeout(7000)
    OVER = "text=Vous avez quitté l'examen"; SOFT = "text=Reprendre le plein écran"; uid = UID['blip1']
    def revenir():
        if st.locator(OVER).count():
            st.locator("button:has-text(\"Revenir à l'examen\")").first.click(); st.wait_for_timeout(1500)
    revenir(); st.wait_for_timeout(5000)
    check("point de départ : la copie est affichée, sans écran « Vous avez quitté l'examen »", st.locator(OVER).count() == 0)
    base = _events(uid, ('window_blur', 'focus_blip', 'fullscreen_exit'))
    BLIP = "async (ms) => { document.hasFocus = () => false; window.dispatchEvent(new Event('blur')); await new Promise(r => setTimeout(r, ms)); document.hasFocus = () => true; window.dispatchEvent(new Event('focus')) }"
    # a) clic sur « Masquer » : le focus quitte la page moins d'une seconde
    st.evaluate(BLIP, 900); st.wait_for_timeout(6000)
    check("interruption de 0,9 s (barre de partage d'écran) : AUCUN écran « Vous avez quitté l'examen »", st.locator(OVER).count() == 0)
    ev = _events(uid, ('window_blur', 'focus_blip', 'fullscreen_exit'))
    check("… elle est tracée (focus_blip) mais ne compte PAS comme perte de focus", ev.get('focus_blip', 0) == base.get('focus_blip', 0) + 1 and ev.get('window_blur', 0) == base.get('window_blur', 0), (base, ev))
    # b) l'étudiant quitte VRAIMENT la page : le focus ne revient pas
    st.evaluate("() => { document.hasFocus = () => false; window.dispatchEvent(new Event('blur')) }"); st.wait_for_timeout(2000)
    check("focus perdu depuis 2 s : pas encore d'écran bloquant (tolérance de 3 s)", st.locator(OVER).count() == 0)
    st.wait_for_timeout(3500)
    check("focus perdu depuis plus de 3 s : écran « Vous avez quitté l'examen » comme avant", st.locator(OVER).count() == 1)
    ev = _events(uid, ('window_blur',)); check("… et la perte de focus est comptée (window_blur)", ev.get('window_blur', 0) > base.get('window_blur', 0), ev)
    st.evaluate("() => { document.hasFocus = () => true; window.dispatchEvent(new Event('focus')) }"); revenir(); st.wait_for_timeout(1500)
    check("« Revenir à l'examen » referme aussitôt l'écran", st.locator(OVER).count() == 0)
    # c) la barre de partage fait AUSSI sortir du plein écran, au même instant que le blur
    st.evaluate("""async () => { Object.defineProperty(document, 'fullscreenElement', {configurable: true, get: () => null});
        document.hasFocus = () => false; window.dispatchEvent(new Event('blur')); document.dispatchEvent(new Event('fullscreenchange'));
        await new Promise(r => setTimeout(r, 700)); document.hasFocus = () => true; window.dispatchEvent(new Event('focus')) }""")
    st.wait_for_timeout(6000)
    check("sortie du plein écran + interruption brève : invitation discrète « Reprendre le plein écran »", st.locator(SOFT).count() == 1)
    check("… et AUCUN écran « Vous avez quitté l'examen » (4 s de sondage plus tard)", st.locator(OVER).count() == 0)
    ev = _events(uid, ('fullscreen_exit',)); check("… la sortie du plein écran n'est pas comptée comme violation", ev.get('fullscreen_exit', 0) == base.get('fullscreen_exit', 0), ev)
    # d) sortie du plein écran SANS interruption du focus (touche Échap, bouton du navigateur) : violation comme avant
    st.locator(SOFT).first.click(); st.wait_for_timeout(5500)
    check("sortie du plein écran seule (sans interruption) : écran « Vous avez quitté l'examen » comme avant", st.locator(OVER).count() == 1)
    ev = _events(uid, ('fullscreen_exit',)); check("… et comptée (fullscreen_exit)", ev.get('fullscreen_exit', 0) >= base.get('fullscreen_exit', 0) + 1, ev)
    check("aucune exception de page", not errs9, errs9[:2])

def s10_formules_et_maths(br):
    print("\n== 10. Maths / Programmation et Calcul à variables : formules rendues, saisie standard (capture du 24/11/2026) ==")
    st = new_ctx(br); errs10 = []; st.on('pageerror', lambda e: errs10.append(str(e)[:160]))
    login(st, ctx['students']['math1']); start_exam(st, exam=ctx['exam2']); st.wait_for_timeout(5000)
    if st.locator("button:has-text(\"Revenir à l'examen\")").count(): st.locator("button:has-text(\"Revenir à l'examen\")").first.click(); st.wait_for_timeout(1500)
    body = st.inner_text('body')
    check("calcul à variables : l'énoncé s'affiche (variables remplacées par des valeurs)", 'Calculez l' in body and '{a}' not in body, body[:200])
    check("aucune formule LaTeX brute visible (\\( \\) \\displaystyle \\frac)", not any(t in body for t in ('\\(', '\\displaystyle', '\\frac', '\\infty')), [t for t in ('\\(', '\\displaystyle', '\\frac', '\\infty') if t in body])
    n_math = st.locator('.katex').count()
    check(f"les formules sont rendues (KaTeX) : énoncé du calcul + limite + 3 choix = au moins 6 formules ({n_math})", n_math >= 6, n_math)
    # Calcul à variables : valeur lue (partie 1)
    inp = st.locator('input[inputmode="decimal"]').first
    inp.fill('1,5'); st.wait_for_timeout(300)
    check("calcul à variables : « 1,5 » → « Valeur lue : 1,5 »", st.locator('text=Valeur lue').count() == 1 and '1,5' in st.locator('text=Valeur lue').first.inner_text())
    inp.fill('abc'); st.wait_for_timeout(300)
    check("« abc » → invitation à entrer un nombre (sans terme technique)", st.locator('text=Entrez un nombre').count() == 1)
    inp.fill('1,5'); st.locator('label:has(.katex)').first.click(); st.wait_for_timeout(800)
    if os.environ.get('CEI_E2E_SHOTS'): st.screenshot(path=os.environ['CEI_E2E_SHOTS'] + '/maths_partie1.png')
    # Maths / Programmation : partie rédaction (après la partie 1)
    CODE_TA = '.cm-content[aria-label="Réponse à la question 3"]'
    for _ in range(3):
        if st.locator(CODE_TA).count(): break
        part2 = st.locator('button:has-text("Passer aux questions ouvertes")')
        if part2.count() and part2.first.is_enabled(): part2.first.click(); st.wait_for_timeout(2500); continue
        nxt = st.locator('button:has-text("Suiv.")')
        if nxt.count() and nxt.first.is_enabled(): nxt.first.click(); st.wait_for_timeout(1500)
        else: break
    check("Maths / Programmation : la zone de réponse (éditeur) est affichée", st.locator(CODE_TA).count() == 1)
    DOC = lambda: st.locator('[data-cei-answer]').first.get_attribute('data-cei-answer') or ''      # la question 3 est la première zone de réponse
    body = st.inner_text('body')
    check("énoncé du Maths / Programmation : formules rendues, plus de « \\begin{cases} » brut", '\\begin' not in body and '\\mathbb' not in body and '\\(' not in body.replace('\\( … \\)', ''), [t for t in ('\\begin', '\\mathbb') if t in body])
    check("puces : « • définit… » et non « * définit… »", '• définit' in body and '* définit' not in body)
    check("barre de symboles mathématiques présente (Fraction, Racine, Intégrale…)", st.locator('button[title="Fraction"]').count() == 1 and st.locator('button[title="Intégrale"]').count() == 1)
    ta = st.locator(CODE_TA).first; ta.click()
    st.locator('button[title="Fraction"]').click(); st.wait_for_timeout(400)
    check("« Fraction » insère \\(\\frac{}{}\\) à l'endroit du curseur", '\\(\\frac{' in DOC(), DOC())
    st.keyboard.type('1'); st.keyboard.press('ArrowRight'); st.keyboard.press('ArrowRight'); st.keyboard.type('x'); st.wait_for_timeout(600)
    check("l'aperçu « Aperçu de votre réponse » apparaît dès qu'il y a une formule", st.locator('text=Aperçu de votre réponse').count() == 1)
    check("… et la formule y est rendue", st.locator('text=Aperçu de votre réponse >> xpath=../..').locator('.katex').count() >= 1)
    st.keyboard.press('End'); st.keyboard.press('Enter'); st.keyboard.press('Tab'); st.keyboard.type('code'); st.wait_for_timeout(300)
    check("Tab indente de 4 espaces (au lieu de quitter la zone)", '\n    code' in DOC(), repr(DOC()[-20:]))
    st.keyboard.press('Enter'); st.keyboard.type('suite')
    check("Entrée conserve l'indentation de la ligne précédente", '\n    suite' in DOC(), repr(DOC()[-24:]))
    check("la réponse enregistrée reste le texte brut (LaTeX tel que saisi)", '\\frac{1}{x}' in DOC(), DOC()[:60])
    # éditeur visuel de formules (MathLive)
    st.locator('button:has-text("Éditeur de formule")').click(); st.wait_for_selector('math-field', timeout=20000); st.wait_for_timeout(800)
    check("éditeur visuel de formules (MathLive) affiché", st.locator('math-field').count() == 1)
    st.evaluate("(l) => document.querySelector('math-field').setValue(l)", '\\frac{a+b}{2}'); st.wait_for_timeout(300)
    n_before = st.locator('text=Aperçu de votre réponse >> xpath=../..').locator('.katex').count()
    st.locator('button:has-text("Insérer dans la réponse")').click(); st.wait_for_timeout(600)
    check("« Insérer dans la réponse » ajoute la formule en LaTeX", '\\frac{a+b}{2}' in DOC(), repr(DOC()))
    check("… et elle apparaît rendue dans l'aperçu", st.locator('text=Aperçu de votre réponse >> xpath=../..').locator('.katex').count() > n_before)
    if os.environ.get('CEI_E2E_SHOTS'): st.screenshot(path=os.environ['CEI_E2E_SHOTS'] + '/maths_partie2.png')
    st.locator('button:has-text("Fermer l’éditeur de formule")').first.click()
    # coloration syntaxique : langage Python
    Q3_LN = '.cm-editor:has([aria-label="Réponse à la question 3"]) .cm-lineNumbers'
    check("démonstration LaTeX : pas de numéros de ligne", st.locator(Q3_LN).count() == 0)
    st.locator('select[aria-label="Langage de la réponse"]').select_option('python'); st.wait_for_timeout(1200)
    st.locator(CODE_TA).first.click(); st.keyboard.press('Control+a'); st.keyboard.press('Delete'); st.keyboard.type('def f(x):'); st.keyboard.press('Enter'); st.keyboard.type('return x'); st.wait_for_timeout(500)
    check("code Python : numéros de ligne affichés", st.locator(Q3_LN).count() == 1)
    cols = st.evaluate("""() => { const c = getComputedStyle(document.querySelector('.cm-content')).color;
        const sp = [...document.querySelectorAll('.cm-content .cm-line span')].map(s => [s.textContent, getComputedStyle(s).color]); return {base: c, spans: sp} }""")
    kw = [c for t, c in cols['spans'] if t.strip() in ('def', 'return')]
    check("code Python : les mots-clés (def, return) sont colorés (≠ couleur du texte)", len(kw) >= 1 and all(c != cols['base'] for c in kw), cols)
    check("la réponse enregistrée reste le code brut", DOC() == 'def f(x):\n    return x', repr(DOC()))
    if os.environ.get('CEI_E2E_SHOTS'): st.screenshot(path=os.environ['CEI_E2E_SHOTS'] + '/maths_partie2_python.png')
    check("aucune exception de page", not errs10, errs10[:2])

def s11_code_avec_tests(br):
    print("\n== 11. Question de code : exécution DANS LE NAVIGATEUR (Python en WebAssembly) par l'étudiant, puis tests cachés exécutés par l'enseignant ==")
    st = new_ctx(br); errs11 = []; st.on('pageerror', lambda e: errs11.append(str(e)[:160]))
    seen_att = []; net11 = []
    st.on('request', lambda rq: (seen_att.append(__import__('re').search(r'/api/exam_attempts/(\d+)/', rq.url).group(1)) if __import__('re').search(r'/api/exam_attempts/(\d+)/code_info', rq.url) else None, net11.append(rq.url) if '/code_run' in rq.url else None))
    login(st, ctx['students']['code1']); start_exam(st, exam=ctx['exam2']); st.wait_for_timeout(5000)
    if st.locator("button:has-text(\"Revenir à l'examen\")").count(): st.locator("button:has-text(\"Revenir à l'examen\")").first.click(); st.wait_for_timeout(1500)
    st.locator('input[inputmode="decimal"]').first.fill('1,5'); st.locator('label:has(.katex)').first.click(); st.wait_for_timeout(800)
    for _ in range(3):
        if st.locator('.cm-content[aria-label="Réponse à la question 4"]').count(): break
        part2 = st.locator('button:has-text("Passer aux questions ouvertes")')
        if part2.count() and part2.first.is_enabled(): part2.first.click(); st.wait_for_timeout(2500)
        else: break
    Q4 = '.cm-content[aria-label="Réponse à la question 4"]'
    check("question 4 (code) affichée", st.locator(Q4).count() == 1)
    st.wait_for_timeout(2500)
    check("le langage de la question (Python) est imposé : pas de menu de choix, pastille « Python »", st.locator('text=Python').count() >= 1 and st.locator('select[aria-label="Langage de la réponse"]').count() == 1, st.locator('select[aria-label="Langage de la réponse"]').count())
    check("tests d'exemple affichés (2 visibles : « 3 4 » → 7, « 10 20 » → 30)", st.locator('text=Tests d\'exemple').count() == 1 and st.locator('td:has-text("3 4")').count() >= 1 and st.locator('td:has-text("10 20")').count() >= 1)
    check("« 2 autres tests seront évalués à la correction » (sans en révéler le contenu)", st.locator('text=2 autres tests seront évalués à la correction').count() == 1)
    html = st.content()
    check("AUCUN test caché dans la page (« -5 5 », « 101 »)", '-5 5' not in html and '>101<' not in html)
    btn = st.locator('button:has-text("Tester mon code")')
    check("« Tester mon code » inactif tant qu'il n'y a pas de code", btn.count() == 1 and not btn.first.is_enabled())
    def ecrire(code):
        st.locator(Q4).click(); st.keyboard.press('Control+a'); st.keyboard.press('Delete'); st.keyboard.type(code)
    ecrire('a,b=map(int,input().split())\nprint(a+b)'); st.wait_for_timeout(500)
    btn.first.click(); st.wait_for_selector('text=réussis sur 2', timeout=90000)
    check("code juste : « 2 tests réussis sur 2 »", st.locator('text=2 tests réussis sur 2').count() == 1 and st.locator('text=✔ Réussi').count() == 2)
    if os.environ.get('CEI_E2E_SHOTS'): st.screenshot(path=os.environ['CEI_E2E_SHOTS'] + '/code_tests_ok.png', full_page=False)
    ecrire('a,b=map(int,input().split())\nprint(a-b)'); st.wait_for_timeout(400)
    btn.first.click(); st.wait_for_selector('text=0 test réussi sur 2', timeout=60000)
    check("code faux : « 0 test réussi sur 2 », ce que le programme affiche est montré", st.locator('text=✘ Échec').count() == 2 and 'Votre programme affiche' in st.inner_text('body'))
    ecrire('while True:\n    pass'); st.wait_for_timeout(400)
    btn.first.click(); st.wait_for_selector('text=met trop de temps', timeout=90000)
    check("boucle infinie : « met trop de temps à s'exécuter » (arrêtée au délai, la page reste utilisable)", st.locator("text=met trop de temps").count() >= 1 and btn.first.is_enabled())
    ecrire('print(1/0)'); st.wait_for_timeout(400)
    btn.first.click(); st.wait_for_selector('text=0 test réussi sur 2', timeout=60000)
    check("erreur d'exécution : message de l'erreur du programme, pas de texte d'infrastructure", 'ZeroDivisionError' in st.inner_text('body') and 'Piston' not in st.inner_text('body') and 'isolate' not in st.inner_text('body') and 'Pyodide' not in st.inner_text('body'))
    check("le code reste enregistré tel que saisi (réponse brute)", (st.locator('[data-cei-answer]').nth(1).get_attribute('data-cei-answer') or '') == 'print(1/0)')
    check("l'exécution n'a JAMAIS touché nos serveurs (aucune requête « code_run »)", not net11, net11)
    # ── Côté enseignant : tests cachés exécutés dans SON navigateur, note enregistrée ──
    ecrire('a,b=map(int,input().split())\nprint(a+b)')
    att = seen_att[0] if seen_att else None
    for _ in range(40):                                                                    # attend que la sauvegarde automatique ait enregistré le dernier code
        got = subprocess.run([os.path.join(API_ROOT, '.venv-base/bin/python'), '-c', f"from models import *\ns=get_session();print('SAVED' if 'a+b' in (s.query(ExamAttempt).get({att}).answers or '') else 'WAIT')"], cwd=API_ROOT, capture_output=True, text=True).stdout.strip().splitlines()[-1:]
        if got == ['SAVED']: break
        st.wait_for_timeout(3000)
    check("identifiant de la copie relevé", bool(att), seen_att)
    ad = new_ctx(br); errs11b = []; ad.on('pageerror', lambda e: errs11b.append(str(e)[:160])); login(ad, ctx['adm'])
    ad.goto(f"{BASE}/dashboard/professor/attempts/{att}"); ad.wait_for_selector("text=Tests du code de l'étudiant", timeout=40000)
    check("la page de correction affiche « Tests du code de l'étudiant » (question 4, python)", ad.locator('text=Question 4').count() >= 1 and ad.locator('button:has-text("Exécuter les tests")').count() == 1)
    ad.locator('button:has-text("Exécuter les tests")').first.click()
    try: ad.wait_for_selector('text=/test\\(s\\) réussi\\(s\\)/', timeout=120000)
    except Exception: t_ = text(ad); i_ = t_.find('Tests du code'); print('   [diagnostic] panneau :', t_[i_:i_ + 700], '| ALERTES :', [x for x in t_.split(' | ') if any(k in x.lower() for k in ('erreur', 'impossible', 'changé', 'relancez', 'pas pu'))][:4])
    check("4 tests exécutés (2 visibles + 2 CACHÉS) : « 4/4 test(s) réussi(s) »", ad.locator('text=4/4 test(s) réussi(s)').count() >= 1 and ad.locator('text=✔ Réussi').count() == 4)
    check("les tests cachés sont signalés « caché » à l'enseignant seulement", ad.locator('span:has-text("caché")').count() == 2)
    out = subprocess.run([os.path.join(API_ROOT, '.venv-base/bin/python'), '-c', f"from models import get_session\nfrom sqlalchemy import text\ns=get_session();print(s.execute(text(\"select fraction,summary from code_test_results where attempt_id={att} and num='4'\")).fetchall())"], cwd=API_ROOT, capture_output=True, text=True).stdout.strip().splitlines()[-1]
    check("résultat enregistré côté serveur (fraction 1.0)", "1.0" in out, out)
    # exécution groupée : copie rendue, résultat effacé → le bouton de l'examen la retrouve et la teste
    subprocess.run([os.path.join(API_ROOT, '.venv-base/bin/python'), '-c', f"from models import *\nfrom sqlalchemy import text\ns=get_session()\na=s.query(ExamAttempt).get({att})\na.status=AttemptStatus.SUBMITTED\ns.execute(text('delete from code_test_results where attempt_id={att}'))\ns.commit()"], cwd=API_ROOT, capture_output=True, text=True)
    ad.goto(f"{BASE}/dashboard/professor/online-correction"); ad.wait_for_selector('button:has-text("Tester le code")', timeout=40000)
    check("page de correction des examens : bouton « Tester le code (1 copie) » pour l'examen", ad.locator('button:has-text("Tester le code (1 copie)")').count() >= 1)
    ad.locator('button:has-text("Tester le code")').first.click(); ad.wait_for_selector('text=question(s) de code testée(s)', timeout=120000)
    out = subprocess.run([os.path.join(API_ROOT, '.venv-base/bin/python'), '-c', f"from models import get_session\nfrom sqlalchemy import text\ns=get_session();print(s.execute(text(\"select fraction from code_test_results where attempt_id={att} and num='4'\")).fetchall())"], cwd=API_ROOT, capture_output=True, text=True).stdout.strip().splitlines()[-1]
    check("exécution groupée : la copie est testée et le résultat enregistré (fraction 1.0)", "1.0" in out, out)
    check("le bouton disparaît une fois toutes les copies testées", ad.locator('button:has-text("Tester le code")').count() == 0)
    check("aucune exception de page", not errs11 and not errs11b, (errs11 + errs11b)[:2])
    ad.context.close(); st.context.close()

def s7_evenements_une_fois(br):
    print("\n== 7. Message et appel du surveillant : chaque événement n'arrive qu'UNE fois chez l'étudiant (relève de 30 s comprise) ==")
    name = 'ZZ RG dup1'; MSG = 'Merci de rester face à la caméra (essai automatique)'
    st = new_ctx(br, perms=('camera', 'microphone', 'notifications')); login(st, ctx['students']['dup1']); start_exam(st); st.wait_for_timeout(5000)
    sv = new_ctx(br); errs7 = []
    for pg_ in (st, sv): pg_.on('pageerror', lambda e: errs7.append(str(e)[:160]))        # une exception de page (ex. erreur React 310 : page blanche) doit faire échouer le scénario
    login(sv, ctx['adm']); sv.goto(f"{BASE}/proctor/monitor/{ctx['exam']}"); sv.wait_for_timeout(12000)
    check("la page de surveillance et la copie de l'étudiant s'ouvrent sans exception", not errs7, errs7[:2])
    # DEUX messages décalés : la relève du serveur a lieu toutes les 30 s à une phase inconnue ; l'ancienne protection ne tenait que 10 s, donc au moins l'un des deux tombait hors de sa portée
    for k, txt in enumerate(('Merci de rester face à la caméra (essai 1)', 'Gardez votre écran visible (essai 2)'), 1):
        ok = sv.evaluate(CLICK_IN_CARD, [name, 'Message'])
        check(f"message {k} : le surveillant trouve l'étudiant dans sa liste et ouvre « Message »", ok)
        if not ok: continue
        sv.fill('textarea', txt); sv.locator('button:has-text("Envoyer")').last.click()
        try: st.wait_for_selector("text=Message de l'Enseignant", timeout=20000); recu = True
        except Exception: recu = False
        check(f"message {k} : l'étudiant le reçoit", recu)
        if recu:
            st.locator('button:has-text("J\'ai compris")').first.click(); st.wait_for_timeout(500)
            st.wait_for_timeout(42000)                       # plus que la relève du serveur (30 s)
            check(f"message {k} : l'étudiant ne le revoit PAS après la relève du serveur", st.locator("text=Message de l'Enseignant").count() == 0)
    ok = sv.evaluate(CLICK_IN_CARD, [name, 'Appel privé'])
    check("le surveillant lance un appel privé", ok)
    if ok:
        try: st.wait_for_selector('text=Appel du Surveillant', timeout=20000); recu = True
        except Exception: recu = False
        check("l'étudiant voit la fenêtre d'appel", recu)
        if recu:
            st.locator('button:has-text("Refuser")').first.click(); st.wait_for_timeout(500)
            st.wait_for_timeout(42000)
            check("… et elle NE réapparaît PAS après la relève du serveur (30 s)", st.locator('text=Appel du Surveillant').count() == 0)
    check("aucune exception de page pendant tout le scénario", not errs7, errs7[:2])
    for x in (st, sv): x.context.close()

def s12_rappel_apres_fin_d_appel(br):
    print("\n== 12. Le surveillant rappelle juste après avoir raccroché : le NOUVEL appel ne doit pas être coupé par l'ancienne « fin d'appel » (test CEI Examen du 30/11) ==")
    name = 'ZZ RG appel1'; errs = []
    st = new_ctx(br, perms=('camera', 'microphone', 'notifications')); login(st, ctx['students']['appel1']); start_exam(st); st.wait_for_timeout(5000)
    sv = new_ctx(br)
    for pg_ in (st, sv): pg_.on('pageerror', lambda e: errs.append(str(e)[:160]))
    login(sv, ctx['adm']); sv.goto(f"{BASE}/proctor/monitor/{ctx['exam']}"); sv.wait_for_timeout(12000)
    def appeler(k):
        ok = sv.evaluate(CLICK_IN_CARD, [name, 'Appel privé'])
        if not ok: sv.wait_for_timeout(8000); ok = sv.evaluate(CLICK_IN_CARD, [name, 'Appel privé'])      # la tuile n'apparaît qu'une fois la caméra de l'étudiant publiée
        check(f"appel {k} : le surveillant appelle l'étudiant", ok, text(sv)[:300])
        if not ok: return False
        try: st.wait_for_selector('text=Appel du Surveillant', timeout=20000); st.locator('button:has-text("Accepter")').first.click(); st.wait_for_timeout(4000)
        except Exception: check(f"appel {k} : l'étudiant reçoit et accepte", False); return False
        en_cours = st.locator('text=Appel privé avec le surveillant').first.is_visible()
        check(f"appel {k} : l'étudiant est en communication", en_cours); return en_cours
    if appeler(1):
        sv.locator('button:has-text("Terminer")').last.click(); sv.wait_for_timeout(1500)           # raccroche ; l'étudiant n'en est averti que par la relève (≤ 30 s)
        if appeler(2):
            st.wait_for_timeout(45000)                                                              # plus que la relève du serveur : c'est elle qui coupait le nouvel appel
            check("appel 2 : toujours en communication APRÈS la relève (l'ancienne fin d'appel ne le coupe plus)", st.locator('text=Appel privé avec le surveillant').first.is_visible())
            sv.locator('button:has-text("Terminer")').last.click(); st.wait_for_timeout(45000)
            check("la vraie fin de l'appel 2 est bien appliquée chez l'étudiant", not st.locator('text=Appel privé avec le surveillant').first.is_visible())
    check("aucune exception de page pendant tout le scénario", not errs, errs[:2])
    for x in (st, sv): x.context.close()

def s4_remise_et_autorisations(br):
    print('\n== 4. Remise de la copie sur réseau instable, et autorisations refusées ==')
    pg = new_ctx(br); login(pg, ctx['students']['remise']); start_exam(pg); pg.wait_for_timeout(6000)
    pg.route('**/api/exam_attempts/*/submit', lambda r: r.abort()); pg.route('**/api/exam_attempts/*/save', lambda r: r.abort())
    btn = pg.locator('button:has-text("Soumettre"), button:has-text("Terminer"), button:has-text("Rendre")')
    if btn.count():
        btn.first.click(); pg.wait_for_timeout(1500)
        for lab in ('Oui', 'Confirmer', 'Soumettre'):
            b = pg.locator(f'button:has-text("{lab}")')
            if b.count() > 1 or (b.count() and lab != 'Soumettre'):
                try: b.last.click(); break
                except Exception: pass
        pg.wait_for_timeout(5000); t = text(pg)
        check("réseau coupé : écran « Connexion instable… Ne fermez pas cette page » (exercices masqués)", 'Connexion instable' in t and 'Ne fermez pas' in t, t[:160])
        pg.unroute('**/api/exam_attempts/*/submit'); pg.unroute('**/api/exam_attempts/*/save')
        pg.locator('button:has-text("Réessayer maintenant")').click(); pg.wait_for_timeout(5000); t = text(pg)
        check("réseau rétabli : « Copie soumise ! » avec la date et l'heure de remise", 'Copie soumise' in t and ' à ' in t, t[:160])
    else:
        check("bouton de remise trouvé", False)
    pg.context.close()
    # Navigateur SANS acceptation automatique des autorisations : l'étudiant refuse réellement l'accès à la caméra
    br2 = PWH[0].chromium.launch(executable_path=CHROME, headless=True, args=['--use-fake-device-for-media-stream', f'--host-resolver-rules=MAP {HOST} 127.0.0.1', '--ignore-certificate-errors'])
    pp = new_ctx(br2, perms=()); login(pp, ctx['students']['perm']); start_exam(pp, 4000, full=False)
    try: pp.click('button:has-text("Autoriser et commencer")'); pp.wait_for_timeout(3500)
    except Exception: pass
    t = text(pp)
    check("autorisation refusée : message précis (cadenas / réglages) au lieu d'un message générique", 'cadenas' in t or 'Réglages' in t or 'Windows' in t, t[:200])
    check("… et le bouton devient « Réessayer »", pp.locator('button:has-text("Réessayer")').count() > 0)
    pp.context.close(); br2.close()

if __name__ == '__main__':
    only = sys.argv[2:] 
    with sync_playwright() as p:
        PWH.append(p)
        br = p.chromium.launch(executable_path=CHROME, headless=True, args=['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', f'--host-resolver-rules=MAP {HOST} 127.0.0.1', '--ignore-certificate-errors'])
        for name, fn in (('1', s1_entree_et_reprise), ('2', s2_camera_et_abonnements), ('3', s3_test_technique), ('5', s5_test_poste_sans_connexion), ('6', s6_fermeture_au_clic), ('7', s7_evenements_une_fois), ('8', s8_etudiant_ne_commande_pas_les_autres), ('9', s9_interruption_breve_du_focus), ('10', s10_formules_et_maths), ('11', s11_code_avec_tests), ('12', s12_rappel_apres_fin_d_appel), ('4', s4_remise_et_autorisations)):
            if only and name not in only: continue
            try: fn(br)
            except Exception as e: check(f'scénario {name} : exécution sans erreur', False, repr(e)[:900])
        br.close()
    bad = [n for n, ok in RES if not ok]
    print(f"\n{len(RES) - len(bad)}/{len(RES)} vérifications réussies" + (f" — ÉCHECS : {bad}" if bad else ''))
    sys.exit(1 if bad else 0)
