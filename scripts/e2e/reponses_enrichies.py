"""Éditeur à mise en forme EN NAVIGATEUR RÉEL (serveur LOCAL uniquement) : l'étudiant compose un tableau, du gras et du souligné, la copie est enregistrée
puis rouverte, et l'enseignant la voit telle que composée.

    cd cei-api-v2 && env -u ELECTRON_RUN_AS_NODE /tmp/pwenv/bin/python scripts/e2e/reponses_enrichies.py
Prérequis : site local à jour (cd cei-next && ./build-local.sh) et API locale redémarrée. Les données de test sont supprimées en fin d'exécution."""
import os, sys, json, glob, uuid, time
from datetime import datetime, timedelta
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
PYV = None
from playwright.sync_api import sync_playwright

BASE = os.environ.get('CEI_E2E_BASE', 'https://dev-cei.ddns.net'); HOST = BASE.split('//')[1].split('/')[0]
CHROME = os.environ.get('CEI_E2E_CHROME') or (sorted(glob.glob('/root/.cache/ms-playwright/chromium-*/chrome-linux*/chrome')) or [None])[-1]
RES = []
def check(nom, ok, detail=''):
    RES.append((nom, bool(ok))); print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {str(detail)[:600]}' if detail and not ok else ''), flush=True)

# ---- données (via l'ORM de l'API, dans un processus à part pour ne pas mélanger les environnements) ----
SETUP = r'''
import sys, os, json, uuid
sys.path.insert(0, %r); os.chdir(%r)
from app import app
from models import *
from flask_bcrypt import Bcrypt
from datetime import datetime, timedelta
PW = 'E2eRich!2026'; pw = Bcrypt().generate_password_hash(PW).decode(); tag = uuid.uuid4().hex[:6]
s = get_session(); now = datetime.utcnow()
mk = lambda role, n: User(email=f'zz_rich_{n}_{tag}@test.local', full_name=f'ZZ Rich {n}', role=role, is_active=True, email_verified=True, has_email=True, password_hash=pw)
adm = mk(UserRole.ADMIN, 'adm'); st = mk(UserRole.STUDENT, 'etu'); st2 = mk(UserRole.STUDENT, 'etu2'); s.add_all([adm, st, st2]); s.commit()
ec = s.query(EC).filter(EC.ue_id.isnot(None)).first()
sub = Subject(title='ZZ rich', content='1. Tracez le bilan simplifié au 31/12 et commentez-le. [OUVERT]\n', rubric='Question 1 (5 pts) : bilan équilibré', creator_id=adm.id, ec_id=ec.id)
s.add(sub); s.commit(); s.add(StudentUEEnrollment(student_id=st.id, ue_id=ec.ue_id)); s.add(StudentUEEnrollment(student_id=st2.id, ue_id=ec.ue_id)); s.commit()
sub2 = Subject(title='ZZ rich libre', content='Rédigez librement une courte note de synthèse sur la comptabilité des sociétés.\n', rubric='Note libre', creator_id=adm.id, ec_id=ec.id)
s.add(sub2); s.commit()
ex = OnlineExam(subject_id=sub.id, title='ZZ rich', duration_minutes=60, start_time=now - timedelta(minutes=5), end_time=now + timedelta(hours=3), status=ExamStatus.ACTIVE,
                created_by_id=adm.id, enable_rich_answers=True, enable_copy_paste=False)
s.add(ex); s.commit()
ex2 = OnlineExam(subject_id=sub2.id, title='ZZ rich libre', duration_minutes=60, start_time=now - timedelta(minutes=5), end_time=now + timedelta(hours=3), status=ExamStatus.ACTIVE,
                 created_by_id=adm.id, enable_rich_answers=True, enable_copy_paste=True)
s.add(ex2); s.commit()
print(json.dumps({'exam': ex.id, 'sub': sub.id, 'exam2': ex2.id, 'sub2': sub2.id, 'adm': adm.email, 'etu': st.email, 'etu2': st2.email, 'pw': PW, 'uids': [adm.id, st.id, st2.id]}))
''' % (ROOT, ROOT)
TEAR = r'''
import sys, os, json
sys.path.insert(0, %r); os.chdir(%r)
from app import app
from models import *
from sqlalchemy import text
c = json.load(open(sys.argv[1])); s = get_session()
s.execute(text('delete from exam_activity_logs where attempt_id in (select id from exam_attempts where exam_id=:e)'), {'e': c['exam']}) if False else None
for e in (c['exam'], c['exam2']):
    s.execute(text('delete from exam_attempts where exam_id=:i'), {'i': e}); s.execute(text('delete from online_exams where id=:i'), {'i': e})
for u in c['uids'][1:]: s.execute(text('delete from student_ue_enrollments where student_id=:u'), {'u': u})
for sb in (c['sub'], c['sub2']): s.execute(text('delete from subjects where id=:i'), {'i': sb})
for u in c['uids']: s.execute(text('delete from users where id=:i'), {'i': u})
s.commit(); print('nettoyé')
''' % (ROOT, ROOT)
import subprocess
PY = os.path.join(ROOT, '.venv-base/bin/python')
def run_py(code, *args):
    r = subprocess.run([PY, '-c', code, *args], capture_output=True, text=True, cwd=ROOT)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-600:]
def db_answers(attempt_filter):
    code = f"""
import sys, os, json
sys.path.insert(0, {ROOT!r}); os.chdir({ROOT!r})
from app import app
from models import *
s = get_session(); a = s.query(ExamAttempt).filter(ExamAttempt.exam_id=={attempt_filter}).order_by(ExamAttempt.id.desc()).first()
print(json.dumps({{'answers': a.answers if a else None, 'id': a.id if a else None}}))
"""
    return json.loads(run_py(code))

ctx = json.loads(run_py(SETUP)); print('contexte', {k: ctx[k] for k in ('exam', 'sub')})
json.dump(ctx, open('/tmp/e2e_rich_ctx.json', 'w'))
def login(pg, email):
    pg.goto(BASE + '/login'); pg.wait_for_timeout(4500)
    pg.fill('input[type=email]', email); pg.fill('input[type=password]', ctx['pw']); pg.click('button[type=submit]')
    pg.wait_for_url(lambda u: '/login' not in u, timeout=25000)
try:
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=CHROME, headless=True, args=['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', f'--host-resolver-rules=MAP {HOST} 127.0.0.1', '--ignore-certificate-errors'])
        c = br.new_context(viewport={'width': 1366, 'height': 1000}, ignore_https_errors=True, permissions=['camera', 'microphone'])
        c.add_init_script("try{sessionStorage.setItem('cei_vision_mbps',JSON.stringify({v:5,t:Date.now()}))}catch(e){}")
        pg = c.new_page()
        errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        print('\n== Étudiant : composition ==')
        login(pg, ctx['etu'])
        pg.goto(f"{BASE}/exam/{ctx['exam']}"); pg.wait_for_timeout(6000)
        for step in range(5):
            clicked = False
            for label in ("J'accepte et je démarre", "Autoriser et commencer", "Commencer l'examen", "Continuer", "Commencer"):
                b = pg.locator(f'button:has-text("{label}")')
                if b.count() and b.first.is_enabled(): b.first.click(); clicked = True; pg.wait_for_timeout(4000); break
            if not clicked or pg.locator('[role=textbox]').count(): break
        ed = pg.locator('[role=textbox]')
        check('l\'éditeur enrichi remplace la zone de texte', ed.count() == 1 and pg.locator('textarea[placeholder*="Rédigez votre réponse à la question 1"]').count() == 0, pg.inner_text('body')[:200])
        check('barre d\'outils présente (Gras, Souligné, Tableau)', pg.locator('[aria-label="Gras"]').count() == 1 and pg.locator('[aria-label="Souligné"]').count() == 1 and pg.locator('[aria-label="Insérer un tableau"]').count() == 1)
        ed.first.click()
        pg.keyboard.type('Bilan au 31/12 : ')
        pg.locator('[aria-label="Gras"]').click(); pg.keyboard.type('équilibré'); pg.locator('[aria-label="Gras"]').click()
        pg.keyboard.type(' et ')
        pg.locator('[aria-label="Souligné"]').click(); pg.keyboard.type('sain'); pg.locator('[aria-label="Souligné"]').click()
        pg.locator('[aria-label="Insérer un tableau"]').click()
        for lab, val in (('Nombre de lignes', '3'), ('Nombre de colonnes', '2')):       # saisie réelle au clavier, comme un étudiant
            pg.click(f'[aria-label="{lab}"]')
            print('   focus après clic :', pg.evaluate("[document.activeElement.tagName, document.activeElement.getAttribute('aria-label'), document.activeElement.getAttribute('role')]"))
            pg.keyboard.press('Control+A'); pg.keyboard.type(val)
        check('la saisie des dimensions ne tombe pas dans la réponse', '3' not in pg.locator('[role=textbox]').inner_text().replace('31/12', ''), pg.locator('[role=textbox]').inner_text())
        pg.click('button:has-text("Insérer")'); pg.wait_for_timeout(300)
        cells = pg.locator('[role=textbox] th, [role=textbox] td')
        check('tableau 3 × 2 inséré (6 cellules)', cells.count() == 6, cells.count())
        for i, txt in enumerate(('Actif', 'Passif', '100', '100', '50', '50')):
            pg.keyboard.type(txt)
            if i < 5: pg.keyboard.press('Tab')
        check('boutons de tableau visibles dans le tableau (ligne/colonne)', pg.locator('button:has-text("Ligne")').count() >= 2 and pg.locator('button:has-text("Colonne")').count() >= 2)
        pg.locator('button[title="Ajouter une ligne en dessous"]').click(); pg.wait_for_timeout(200)
        check('ajout d\'une ligne', pg.locator('[role=textbox] tr').count() == 4, pg.locator('[role=textbox] tr').count())
        pg.locator('button[title="Supprimer la ligne"]').click(); pg.wait_for_timeout(200)
        check('suppression d\'une ligne', pg.locator('[role=textbox] tr').count() == 3, pg.locator('[role=textbox] tr').count())
        print('\n== Formule ==')
        pg.locator('[aria-label="Formule"]').click()
        pg.wait_for_selector('math-field', timeout=20000)
        pg.locator('math-field').click(); pg.keyboard.type('a+b'); pg.wait_for_timeout(300)
        pg.click('button:has-text("Insérer")'); pg.wait_for_timeout(600)
        check('formule insérée et affichée avec KaTeX dans l\'éditeur', pg.locator('[role=textbox] .cei-math .katex').count() == 1, pg.locator('[role=textbox]').inner_html()[:300])
        pg.locator('[role=textbox] .cei-math').first.dblclick(); pg.wait_for_selector('math-field', timeout=20000); pg.wait_for_timeout(500)
        check('double-clic : la formule se rouvre pour modification', 'Modifiez la formule' in pg.inner_text('body') and 'a+b' in str(pg.evaluate("document.querySelector('math-field').getValue('latex')")))
        pg.locator('math-field').click(); pg.keyboard.press('End'); pg.keyboard.type('+c'); pg.click('button:has-text("Enregistrer")'); pg.wait_for_timeout(600)
        check('formule modifiée (a+b+c)', pg.locator('[role=textbox] .cei-math').first.get_attribute('data-latex') == 'a+b+c', pg.locator('[role=textbox] .cei-math').first.get_attribute('data-latex'))
        pg.wait_for_timeout(34000)                                 # enregistrement automatique (toutes les 30 s)
        d = db_answers(ctx['exam']); ans = json.loads(d['answers'] or '{}') if d['answers'] else {}
        rich = ans.get('pq_1__rich', ''); plain = ans.get('pq_1', '')
        print('   réponses en base :', (d['answers'] or '')[:400])
        check('enregistré : gras / souligné / tableau dans la version mise en forme', '<strong>équilibré</strong>' in rich and '<u>sain</u>' in rich and '<table' in rich and '<th>' in rich, rich[:300])
        check('enregistré : texte brut recalculé avec le tableau en « | a | b | »', '| Actif | Passif |' in plain and '| 100 | 100 |' in plain, plain)
        check('formule enregistrée : data-latex + texte brut \\(…\\)', 'data-latex="a+b+c"' in rich and '\\(a+b+c\\)' in plain, (rich[-250:], plain))
        check('aucune balise interdite stockée', not any(x in rich for x in ('<script', 'style=', 'onclick', '<colgroup', '<img')), rich[:200])

        print('\n== Collage interdit (copier/coller désactivé) ==')
        pg.evaluate("navigator.clipboard && navigator.clipboard.writeText('TEXTE EXTERNE COLLE')") if False else None
        before = pg.locator('[role=textbox]').inner_text()
        pg.evaluate("""() => { const el = document.querySelector('[role=textbox]'); el.focus();
          const dt = new DataTransfer(); dt.setData('text/plain', 'TEXTE EXTERNE COLLE'); dt.setData('text/html', '<b>TEXTE EXTERNE COLLE</b>');
          el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})) }""")
        pg.wait_for_timeout(500)
        check('un collage est refusé quand l\'examen l\'interdit', 'TEXTE EXTERNE COLLE' not in pg.locator('[role=textbox]').inner_text() and pg.locator('[role=textbox]').inner_text() == before)

        print('\n== Reprise après rechargement ==')
        pg.reload(); pg.wait_for_timeout(7000)
        for _ in range(4):
            if pg.locator('[role=textbox]').count(): break
            for label in ("Reprendre", "J'accepte et je démarre", "Autoriser et commencer", "Commencer l'examen", "Continuer", "Commencer"):
                b = pg.locator(f'button:has-text("{label}")')
                if b.count() and b.first.is_enabled(): b.first.click(); pg.wait_for_timeout(4000); break
        pg.wait_for_timeout(2500)
        check('après rechargement : le tableau et le gras sont restitués', pg.locator('[role=textbox] table').count() == 1 and pg.locator('[role=textbox] strong').count() == 1 and pg.locator('[role=textbox] u').count() == 1,
              pg.locator('[role=textbox]').inner_html()[:300] if pg.locator('[role=textbox]').count() else pg.inner_text('body')[:200])
        check('après rechargement : la formule est restituée', pg.locator('[role=textbox] .cei-math .katex').count() == 1)
        check('aucune erreur JavaScript dans la page', not errs, errs[:3])

        print('\n== Remise puis vue de l\'enseignant ==')
        sub_btn = pg.locator('button:has-text("Soumettre"), button:has-text("Terminer"), button:has-text("Rendre")')
        print('   boutons de remise trouvés :', sub_btn.count())
        # la remise passe par l'API (même route que le bouton) : plus fiable que le dialogue de confirmation
        att = db_answers(ctx['exam'])['id']
        tok = pg.evaluate("""async () => { const r = await fetch('/api/auth/refresh', {method:'POST', credentials:'include'}); const j = await r.json(); return j.access_token }""")
        r = pg.evaluate("""async ([aid, tok]) => { const r = await fetch('/api/exam_attempts/'+aid+'/submit', {method:'POST', headers:{'Content-Type':'application/json','Authorization':'Bearer '+tok}, body: JSON.stringify({})}); return r.status }""", [att, tok])
        check('remise de la copie acceptée', r == 200, r)
        c2 = br.new_context(viewport={'width': 1366, 'height': 1000}, ignore_https_errors=True); pa = c2.new_page()
        login(pa, ctx['adm'])
        pa.goto(f"{BASE}/dashboard/professor/attempts/{att}"); pa.wait_for_timeout(6000)
        check('enseignant : la réponse s\'affiche avec son tableau et son gras', pa.locator('table').count() >= 1 and pa.locator('strong:has-text("équilibré")').count() >= 1, pa.inner_text('main')[:300] if pa.locator('main').count() else pa.inner_text('body')[-400:])
        check('enseignant : la formule est affichée (KaTeX)', pa.locator('.cei-math-view .katex').count() >= 1)
        check('enseignant : cellules du tableau lisibles', pa.locator('th:has-text("Actif")').count() >= 1 and pa.locator('td:has-text("100")').count() >= 2)
        pa.screenshot(path='/tmp/w/rich_enseignant.png', full_page=False)
        pg.screenshot(path='/tmp/w/rich_etudiant.png')
        print('\n== Zone de repli (sujet sans question détectée) ==')
        c3 = br.new_context(viewport={'width': 1366, 'height': 1000}, ignore_https_errors=True, permissions=['camera', 'microphone'])
        c3.add_init_script("try{sessionStorage.setItem('cei_vision_mbps',JSON.stringify({v:5,t:Date.now()}))}catch(e){}")
        p3 = c3.new_page(); login(p3, ctx['etu2'])
        p3.goto(f"{BASE}/exam/{ctx['exam2']}"); p3.wait_for_timeout(6000)
        for _ in range(5):
            if p3.locator('[role=textbox]').count(): break
            for label in ("J'accepte et je démarre", "Autoriser et commencer", "Commencer l'examen", "Continuer", "Commencer"):
                b = p3.locator(f'button:has-text("{label}")')
                if b.count() and b.first.is_enabled(): b.first.click(); p3.wait_for_timeout(4000); break
        check('zone de repli : éditeur enrichi', p3.locator('[role=textbox]').count() == 1 and p3.locator('textarea[placeholder*="numéro de chaque question"]').count() == 0, p3.inner_text('body')[:200])
        p3.locator('[role=textbox]').click(); p3.keyboard.type('Synthèse : ')
        p3.locator('[aria-label="Gras"]').click(); p3.keyboard.type('capital social'); p3.locator('[aria-label="Gras"]').click()
        p3.wait_for_timeout(34000)
        d3 = db_answers(ctx['exam2']); a3 = json.loads(d3['answers'] or '{}') if d3['answers'] else {}
        check('zone de repli : enregistré sous answer / answer__rich', '<strong>capital social</strong>' in a3.get('answer__rich', '') and a3.get('answer', '').startswith('Synthèse : capital social'), d3['answers'])
        a3id = d3['id']
        tok3 = p3.evaluate("""async () => { const r = await fetch('/api/auth/refresh', {method:'POST', credentials:'include'}); const j = await r.json(); return j.access_token }""")
        r3 = p3.evaluate("""async ([aid, tok]) => { const r = await fetch('/api/exam_attempts/'+aid+'/submit', {method:'POST', headers:{'Content-Type':'application/json','Authorization':'Bearer '+tok}, body: JSON.stringify({})}); return r.status }""", [a3id, tok3])
        pa.goto(f"{BASE}/dashboard/professor/attempts/{a3id}"); pa.wait_for_timeout(6000)
        check('zone de repli : l\'enseignant voit le gras', r3 == 200 and pa.locator('strong:has-text("capital social")').count() >= 1, r3)
        br.close()
finally:
    print(run_py(TEAR, '/tmp/e2e_rich_ctx.json'))
bad = [n for n, ok in RES if not ok]
print(f"\n{len(RES) - len(bad)}/{len(RES)} contrôles OK")
sys.exit(1 if bad else 0)
