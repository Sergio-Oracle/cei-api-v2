#!/bin/bash
# À lancer AVANT tout déploiement de l'API en production : les contrôles qui protègent les notes et l'accès aux examens.
# Refuse (code ≠ 0) si l'un échoue. Usage : cd cei-api-v2 && scripts/verifier_avant_deploiement.sh
cd "$(dirname "$0")/.."
PY=.venv-base/bin/python
ko=0
for t in test_pdf_math_reader test_scan_math_reader test_generation_durcie test_import_corrige_multi test_sante_sujet test_qcm_multi_tout_ou_rien test_xelia_premier test_generation_types_points test_enonces test_corpus_reel test_docx_structure test_phonecam_et_code_affiche test_rubric_sync test_exam_preflight test_appel_surveillant test_evenements_surveillant test_flux_surveillance test_messagerie_personnel test_inscription_publique test_extraction_pdf_repli test_limites_etudiants test_association_corrige test_pause_plafonnee test_risk_score test_tech_test test_reprise_sans_code test_affectation_et_liste test_equilibrage_surveillants test_unites_reponse test_code_execution test_exam_analytics test_audit_20nov test_migrations_sans_verrou test_charge_tableau_de_bord test_portee_surveillant test_sante_examen test_correction_qcm test_correction_parallele test_bareme_correction test_acces_examen test_securite_acces test_parseur_sujets test_exam_settings test_enregistrement test_renouvellement_session test_robustesse_salle test_alerte_seuil test_notifications_professeur test_notifications_batch test_participants_reels test_total_points test_archivage_sujets test_generation_qualite test_horloge_examen test_rattrapage test_avis_changement_note test_avis_changement_note_routes test_code_sortie_client test_mise_a_jour_client test_correction_ancree test_robustesse_correction_generation test_charge_correction; do
  if $PY scripts/$t.py > /tmp/verif_$t.log 2>&1; then echo "OK   $t  ($(grep -o '[0-9]*/[0-9]* vérifications réussies' /tmp/verif_$t.log | tail -1))"
  else echo "ÉCHEC $t  → /tmp/verif_$t.log"; tail -5 /tmp/verif_$t.log; ko=1; fi
done
if bash scripts/controle_noms_indefinis.sh > /tmp/verif_noms_indefinis.log 2>&1; then echo "OK   noms_indefinis  ($(tail -1 /tmp/verif_noms_indefinis.log))"
else echo "ÉCHEC noms_indefinis  → /tmp/verif_noms_indefinis.log"; tail -6 /tmp/verif_noms_indefinis.log; ko=1; fi
# Tests du site (cei-next/scripts/test_*.js) : formules, reconnexion LiveKit, abonnements, santé des médias… (21/11/2026 : jusque-là lancés à la main)
if [ -d ../cei-next/scripts ]; then
  for f in ../cei-next/scripts/test_*.js; do
    n=$(basename "$f" .js)
    if (cd ../cei-next && node "scripts/$n.js" > /tmp/verif_front_$n.log 2>&1); then echo "OK   front/$n  ($(grep -oE '[0-9]+(/[0-9]+)? vérifications réussies' /tmp/verif_front_$n.log | tail -1))"
    else echo "ÉCHEC front/$n  → /tmp/verif_front_$n.log"; tail -5 /tmp/verif_front_$n.log; ko=1; fi
  done
fi
# Moteur d'exécution du code (WebAssembly) dans un Chromium réel : fonctionnement + isolation réseau (24/11/2026)
if [ -f ../cei-next/scripts/test_code_runner.py ] && [ -x /tmp/pwenv/bin/python ]; then
  if (cd ../cei-next && /tmp/pwenv/bin/python scripts/test_code_runner.py > /tmp/verif_front_code_runner.log 2>&1); then echo "OK   front/test_code_runner  ($(grep -oE '[0-9]+(/[0-9]+)? vérifications réussies' /tmp/verif_front_code_runner.log | tail -1))"
  else echo "ÉCHEC front/test_code_runner  → /tmp/verif_front_code_runner.log"; tail -5 /tmp/verif_front_code_runner.log; ko=1; fi
fi
# Brouillon intégré (texte + dessin, privé) dans un Chromium réel : sauvegarde locale, aucune requête réseau, dessin, effacement à la remise (04/12/2026)
if [ -f ../cei-next/scripts/test_scratchpad.py ] && [ -x /tmp/pwenv/bin/python ]; then
  if (cd ../cei-next && /tmp/pwenv/bin/python scripts/test_scratchpad.py > /tmp/verif_front_scratchpad.log 2>&1); then echo "OK   front/test_scratchpad  ($(grep -oE '[0-9]+(/[0-9]+)? vérifications réussies' /tmp/verif_front_scratchpad.log | tail -1))"
  else echo "ÉCHEC front/test_scratchpad  → /tmp/verif_front_scratchpad.log"; tail -5 /tmp/verif_front_scratchpad.log; ko=1; fi
fi
[ $ko -eq 0 ] && echo "== Tout est bon : déploiement autorisé ==" || echo "== DÉPLOIEMENT REFUSÉ =="
exit $ko
