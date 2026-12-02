#!/usr/bin/env python
"""Règle de l'UNCHK (02/12/2026) : pour TOUTE utilisation de l'IA dans CEI, Xelia passe en premier ; les autres fournisseurs ne sont que des relais
en cas de panne de Xelia. Verrouille l'ordre pour les appels texte (n'importe quelle étiquette) et pour l'analyse des médias.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_xelia_premier.py
Aucun fournisseur réel appelé (tous simulés)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import ai_service as A

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

calls = []
def make(name, fail=False, result=None):
    def f(*a, **k):
        calls.append(name)
        if fail: raise Exception(f'{name} en panne')
        return result or f'réponse {name}'
    return f

def setup(fail=(), xelia=True):
    calls.clear()
    A._xelia_key, A._xelia_url = ('k', 'http://xelia.test') if xelia else (None, '')
    A._anthropic_client = object(); A._gemini_clients = [object()]
    A._groq_keys = ['g']; A._cerebras_keys = ['c']; A._openrouter_keys = ['o']; A._deepseek_key = 'd'; A._ollama_key, A._ollama_url = 'k', 'http://o'
    for n, attr in (('Xelia', '_call_xelia'), ('Anthropic', '_call_anthropic'), ('Gemini', '_call_gemini'), ('Groq', '_call_groq'), ('Cerebras', '_call_cerebras'),
                    ('OpenRouter', '_call_openrouter'), ('DeepSeek', '_call_deepseek'), ('Ollama', '_call_ollama')):
        setattr(A, attr, make(n, fail=n in fail))

print('== Appels texte ==')
for label in ('', 'generate-full-exam:qcm[n=3]', 'verify-keys', 'subject-chat', 'correction-copie', 'rag-grounding', 'analyse-risque', 'import-sujet'):
    setup(); r = A.call_ai('sys', 'msg', label=label)
    check(f"étiquette « {label or '(aucune)'} » : Xelia répond, aucun autre fournisseur n'est appelé", calls == ['Xelia'] and r == 'réponse Xelia', calls)
os.environ.pop('AI_PRIMARY', None)
setup(fail=('Xelia',)); r = A.call_ai('sys', 'msg')
check("Xelia en panne : Anthropic prend le relais, Xelia n'est pas réessayé", calls == ['Xelia', 'Anthropic'] and r == 'réponse Anthropic', calls)
setup(fail=('Xelia', 'Anthropic', 'Gemini', 'Groq', 'Cerebras', 'OpenRouter', 'DeepSeek')); r = A.call_ai('sys', 'msg')
check("tous les relais en panne sauf Ollama : ordre Xelia → Anthropic → Gemini → Groq → Cerebras → OpenRouter → DeepSeek → Ollama, Xelia UNE seule fois",
      calls == ['Xelia', 'Anthropic', 'Gemini', 'Groq', 'Cerebras', 'OpenRouter', 'DeepSeek', 'Ollama'] and r == 'réponse Ollama', calls)
setup(fail=('Xelia', 'Anthropic', 'Gemini', 'Groq', 'Cerebras', 'OpenRouter', 'DeepSeek', 'Ollama'))
try: A.call_ai('sys', 'msg'); ok = False
except Exception: ok = True
check("tout en panne : une erreur est levée (jamais de réponse inventée)", ok and calls.count('Xelia') == 1, calls)
setup(xelia=False); r = A.call_ai('sys', 'msg')
check("Xelia non configuré : la chaîne de relais fonctionne seule", calls == ['Anthropic'] and r == 'réponse Anthropic', calls)
os.environ['AI_PRIMARY'] = 'chain'
setup(fail=('Anthropic', 'Gemini', 'Groq', 'Cerebras', 'OpenRouter', 'DeepSeek')); r = A.call_ai('sys', 'msg')
check("AI_PRIMARY=chain (essais seulement) : ancien ordre, Xelia après DeepSeek", calls[-1] == 'Xelia' and calls[0] == 'Anthropic', calls)
os.environ.pop('AI_PRIMARY', None)
setup(); A.call_ai_simple('prompt')
check("call_ai_simple (tâches courtes) : Xelia d'abord aussi", calls == ['Xelia'], calls)

print('\n== Analyse des médias ==')
def media_setup(fail=()):
    setup(fail=fail)
    A._call_xelia_vision = make('Xelia', fail='Xelia' in fail)
    A._call_anthropic_image_analysis = make('Anthropic', fail='Anthropic' in fail)
    A._call_gemini_media_analysis = make('Gemini', fail='Gemini' in fail)
    A._call_ollama_vision = make('Ollama', fail='Ollama' in fail)
    A._extract_video_frame = lambda raw: b'frame'
    A._transcribe_audio = lambda raw, ext: 'bonjour à tous'
    A._analyze_transcript = lambda t, i: (calls.append('texte→call_ai'), A.call_ai('s', t))[1]
media_setup(); r = A.analyze_media('image', b'x', 'a.png', 'image/png', '')
check("image : Xelia d'abord", calls == ['Xelia'], calls)
media_setup(fail=('Xelia',)); r = A.analyze_media('image', b'x', 'a.png', 'image/png', '')
check("image, Xelia en panne : Anthropic en relais", calls == ['Xelia', 'Anthropic'], calls)
media_setup(fail=('Xelia', 'Anthropic', 'Gemini')); r = A.analyze_media('image', b'x', 'a.png', 'image/png', '')
check("image, trois pannes : Ollama en dernier relais", calls == ['Xelia', 'Anthropic', 'Gemini', 'Ollama'], calls)
media_setup(); r = A.analyze_media('video', b'x', 'a.mp4', 'video/mp4', '')
check("vidéo : image extraite analysée par Xelia d'abord (Gemini natif seulement en relais)", calls == ['Xelia'] and 'extraite' in r, (calls, r))
media_setup(fail=('Xelia',)); r = A.analyze_media('video', b'x', 'a.mp4', 'video/mp4', '')
check("vidéo, Xelia en panne : Gemini (analyse native) en relais", calls == ['Xelia', 'Gemini'], calls)
media_setup(); r = A.analyze_media('audio', b'x', 'a.mp3', 'audio/mpeg', '')
check("audio : transcription puis analyse par Xelia d'abord", calls == ['texte→call_ai', 'Xelia'], calls)
media_setup(fail=('Xelia', 'Anthropic', 'Gemini', 'Groq', 'Cerebras', 'OpenRouter', 'DeepSeek', 'Ollama')); r = A.analyze_media('audio', b'x', 'a.mp3', 'audio/mpeg', '')
check("audio, tout en panne : message explicatif, jamais d'exception ni de blocage de l'envoi du média", 'indisponible' in r, r)

bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} vérifications réussies")
sys.exit(1 if bad else 0)
