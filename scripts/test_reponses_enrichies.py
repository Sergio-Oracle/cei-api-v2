#!/usr/bin/env python
"""Réponses à mise en forme (gras, souligné, listes, tableaux) — assainissement + version texte.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_reponses_enrichies.py"""
import os, sys, json, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import rich_answers as R

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

print('== Balises autorisées conservées ==')
h = '<p>Un <strong>gras</strong>, <em>italique</em> et <u>souligné</u>, x<sub>2</sub> y<sup>3</sup></p>'
check('mise en forme simple intacte', R.sanitize_html(h) == h, R.sanitize_html(h))
check('b/i → strong/em', R.sanitize_html('<p><b>a</b><i>b</i></p>') == '<p><strong>a</strong><em>b</em></p>')
t = '<table><tbody><tr><th><p>Actif</p></th><th><p>Passif</p></th></tr><tr><td><p>10</p></td><td><p>20</p></td></tr></tbody></table>'
check('tableau intact', R.sanitize_html(t) == t, R.sanitize_html(t))
l = '<ul><li><p>un</p></li><li><p>deux</p></li></ul><ol><li><p>a</p></li></ol>'
check('listes intactes', R.sanitize_html(l) == l, R.sanitize_html(l))

print('== Sécurité ==')
bad = ['<script>alert(1)</script><p>ok</p>', '<p onclick="x()">a</p>', '<img src=x onerror=alert(1)>texte', '<a href="javascript:alert(1)">lien</a>',
       '<iframe src="https://evil"></iframe>x', '<style>p{display:none}</style>y', '<p style="position:fixed">a</p>',
       '<svg onload=alert(1)><p>z</p></svg>', '<math><mi>x</mi></math>t', '<form action="/x"><input name=a></form>f', '<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>']
for b in bad:
    o = R.sanitize_html(b)
    low = o.lower()
    ok = not any(w in low for w in ('<script', 'onclick', 'onerror', 'javascript', '<iframe', '<style', 'style=', '<img', '<a ', '<svg', '<form', '<input', 'onload', '<math'))
    check(f'neutralisé : {b[:40]}', ok, o)
check('texte échappé conservé comme TEXTE', R.sanitize_html('<p>&lt;b&gt;x&lt;/b&gt;</p>') == '<p>&lt;b&gt;x&lt;/b&gt;</p>')
check('attribut colspan borné', R.sanitize_html('<table><tr><td colspan="3" onclick="x">a</td></tr></table>') == '<table><tr><td colspan="3">a</td></tr></table>',
      R.sanitize_html('<table><tr><td colspan="3" onclick="x">a</td></tr></table>'))
check('colspan absurde ignoré', 'colspan' not in R.sanitize_html('<table><tr><td colspan="9999">a</td></tr></table>'))
check('pas de tableau imbriqué', R.sanitize_html('<table><tr><td><table><tr><td>in</td></tr></table></td></tr></table>').count('<table') == 1)
check('td hors tableau ignoré, texte gardé', R.sanitize_html('<td>seul</td>') == 'seul', R.sanitize_html('<td>seul</td>'))
check('balises non fermées rééquilibrées', R.sanitize_html('<p><strong>a') == '<p><strong>a</strong></p>', R.sanitize_html('<p><strong>a'))
check('<li><li> sans fermeture', R.sanitize_html('<ul><li>a<li>b</ul>') == '<ul><li>a</li><li>b</li></ul>', R.sanitize_html('<ul><li>a<li>b</ul>'))
big_rows = '<table>' + ''.join('<tr><td>x</td></tr>' for _ in range(200)) + '</table>'
check('lignes bornées', R.sanitize_html(big_rows).count('<tr>') <= R.MAX_ROWS)
big_cols = '<table><tr>' + '<td>x</td>' * 100 + '</tr></table>'
check('colonnes bornées', R.sanitize_html(big_cols).count('<td>') <= R.MAX_COLS)
check('taille bornée', len(R.sanitize_html('<p>' + 'a' * 500000 + '</p>')) <= R.MAX_HTML_CHARS + 20)
check('profondeur bornée', R.sanitize_html('<ul>' * 300 + 'x').count('<ul>') <= R.MAX_DEPTH)

print('== Formules ==')
f = '<p>Aire : <span data-latex="\\frac{a}{b}">\\(\\frac{a}{b}\\)</span> cm</p>'
check('formule conservée', R.sanitize_html(f) == f, R.sanitize_html(f))
check('texte brut : formule entre \\( \\)', R.to_text(R.sanitize_html(f)) == 'Aire : \\(\\frac{a}{b}\\) cm', R.to_text(R.sanitize_html(f)))
check('contenu du span ignoré (re-généré depuis data-latex)', R.sanitize_html('<p><span data-latex="x^2"><script>alert(1)</script>PIRATAGE</span></p>') == '<p><span data-latex="x^2">\\(x^2\\)</span></p>', R.sanitize_html('<p><span data-latex="x^2"><script>alert(1)</script>PIRATAGE</span></p>'))
check('span sans data-latex supprimé, texte gardé', R.sanitize_html('<p><span onclick="x()" style="color:red">a</span></p>') == '<p>a</p>', R.sanitize_html('<p><span onclick="x()" style="color:red">a</span></p>'))
check('attributs en trop retirés', R.sanitize_html('<p><span data-latex="x" onclick="x()" class="y">z</span></p>') == '<p><span data-latex="x">\\(x\\)</span></p>')
_inj = [R.sanitize_html('<p><span data-latex=\'"><script>alert(1)</script>\'>x</span></p>'), R.sanitize_html('<p><span data-latex=\'x" onerror="1\'>x</span></p>')]
check('guillemets / chevrons échappés : jamais une balise ni un attribut de plus', all(re.fullmatch(r'<p><span data-latex="[^"<>]*">[^<>]*</span></p>', o) for o in _inj), _inj)
check('délimiteurs retirés du LaTeX', R.sanitize_html('<p><span data-latex="a\\) b \\( c $$ d">x</span></p>') == '<p><span data-latex="a b  c  d">\\(a b  c  d\\)</span></p>', R.sanitize_html('<p><span data-latex="a\\) b \\( c $$ d">x</span></p>'))
check('formule démesurée supprimée', R.sanitize_html('<p>a<span data-latex="' + 'x' * 600 + '">y</span></p>') == '<p>a</p>')
check('nombre de formules borné', R.sanitize_html('<p>' + '<span data-latex="x">x</span>' * 400 + '</p>').count('data-latex') <= R.MAX_FORMULAS)
check('une formule seule est une réponse', R.sanitize_html('<p><span data-latex="x^2">x</span></p>') != '')
check('formule dans une cellule', R.to_text(R.sanitize_html('<table><tr><td><p><span data-latex="x">x</span></p></td></tr></table>')) == '| \\(x\\) |', R.to_text(R.sanitize_html('<table><tr><td><p><span data-latex="x">x</span></p></td></tr></table>')))
check('idempotent', R.sanitize_html(R.sanitize_html(f)) == R.sanitize_html(f))

print('== Vide = vide ==')
for e in ['', '   ', '<p></p>', '<p><br></p>', '<p> </p><p></p>', None, 42]:
    check(f'vide : {e!r}', R.sanitize_html(e) == '')
check('un tableau sans aucun texte n\'est pas une réponse', R.sanitize_html('<table><tr><td></td><td></td></tr></table>') == '')
check('un tableau avec une seule cellule remplie en est une', '<table' in R.sanitize_html('<table><tr><td></td><td>1</td></tr></table>'))

print('== Version texte ==')
check('paragraphes → lignes', R.to_text('<p>un</p><p>deux</p>') == 'un\ndeux', R.to_text('<p>un</p><p>deux</p>'))
check('gras/souligné disparaissent', R.to_text('<p>a <strong>b</strong> <u>c</u></p>') == 'a b c', R.to_text('<p>a <strong>b</strong> <u>c</u></p>'))
check('listes', R.to_text('<ul><li><p>un</p></li><li><p>deux</p></li></ul><ol><li><p>a</p></li><li><p>b</p></li></ol>') == '- un\n- deux\n1. a\n2. b',
      R.to_text('<ul><li><p>un</p></li><li><p>deux</p></li></ul><ol><li><p>a</p></li><li><p>b</p></li></ol>'))
check('tableau → | a | b |', R.to_text(t) == '| Actif | Passif |\n| 10 | 20 |', R.to_text(t))
check('entités décodées', R.to_text('<p>a &amp; b &lt; c</p>') == 'a & b < c', R.to_text('<p>a &amp; b &lt; c</p>'))
check('saut de ligne', R.to_text('<p>a<br>b</p>') == 'a\nb', R.to_text('<p>a<br>b</p>'))
check('ligne vide ignorée dans le texte', R.to_text('<table><tr><td><p>a</p></td></tr><tr><td><p></p></td></tr></table>') == '| a |', R.to_text('<table><tr><td><p>a</p></td></tr><tr><td><p></p></td></tr></table>'))
check('texte avant/après tableau', R.to_text('<p>Avant</p>' + t + '<p>Après</p>') == 'Avant\n| Actif | Passif |\n| 10 | 20 |\nAprès')

print('== Charge de réponses ==')
raw = json.dumps({'pq_1': 'ancien texte', 'pq_2': 'x', 'pq_2__rich': '<p>Résultat : <strong>12</strong></p><script>1</script>', 'pq_3': 'QCM B'})
out = json.loads(R.normalize_answers(raw))
check('texte brut recalculé par le serveur', out['pq_2'] == 'Résultat : 12', out)
check('HTML assaini stocké', out['pq_2__rich'] == '<p>Résultat : <strong>12</strong></p>', out)
check('autres réponses intactes', out['pq_1'] == 'ancien texte' and out['pq_3'] == 'QCM B')
forged = json.dumps({'pq_1': 'texte falsifié', 'pq_1__rich': '<p>vrai contenu</p>'})
check('le client ne peut pas imposer un texte brut différent', json.loads(R.normalize_answers(forged))['pq_1'] == 'vrai contenu')
emptied = json.loads(R.normalize_answers(json.dumps({'pq_1': 'reste', 'pq_1__rich': '<p></p>'})))
check('réponse enrichie vidée → plus rien', emptied == {'pq_1': ''}, emptied)
check('sans mise en forme : chaîne rendue telle quelle (même objet)', R.normalize_answers('{"pq_1":"a"}') == '{"pq_1":"a"}')
check('JSON illisible rendu tel quel', R.normalize_answers('{pas du json __rich') == '{pas du json __rich')
d = {'pq_1': 'a', 'pq_1__rich': '<p><b>a</b></p>'}
check('dict accepté, type conservé', isinstance(R.normalize_answers(d), dict) and R.normalize_answers(dict(d))['pq_1__rich'] == '<p><strong>a</strong></p>')
check('valeur non texte ignorée', json.loads(R.normalize_answers(json.dumps({'pq_1': 'a', 'pq_1__rich': {'x': 1}}))) == {'pq_1': ''})
check('plain_answers retire les clés riches', R.plain_answers(d) == {'pq_1': 'a'})
check('idempotent', R.normalize_answers(R.normalize_answers(raw)) == R.normalize_answers(raw))

bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} contrôles OK")
sys.exit(1 if bad else 0)
