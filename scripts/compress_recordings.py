#!/usr/bin/env python
"""Optimiseur d'enregistrements : ré-encode les MP4 d'examen pour qu'ils occupent le moins de place possible,
SANS changer le codec (H.264 + AAC : lisible dans tous les navigateurs, contrairement à H.265/AV1).

Pourquoi : l'egress LiveKit encode en TEMPS RÉEL (réglages rapides, peu efficaces). Un second passage hors ligne
(x264 « slow », qualité constante CRF, débit plafonné, moov en tête de fichier) donne en général un fichier bien plus petit
à qualité visuelle égale, surtout pour des mosaïques de visages quasi immobiles.

Sécurité (jamais de perte) :
  - le fichier n'est remplacé que si le nouveau est lisible, de même durée (±2 %) et d'au moins 10 % plus petit ;
  - sinon l'original est conservé et simplement marqué « déjà traité » (pas de nouvel essai) ;
  - fichiers trop récents ignorés (--min-age), un seul traitement à la fois (verrou), priorité basse (nice 19) ;
  - par défaut : SIMULATION (rien n'est modifié). Ajouter --apply pour agir ;
  - par défaut aussi : ne rien faire pendant qu'un examen est en cours (--no-exam-guard pour passer outre).

Usage (depuis cei-api-v2, environnement du projet) :
    python scripts/compress_recordings.py                      # simulation : liste ce qui serait traité
    python scripts/compress_recordings.py --apply              # traite (jusqu'à --max-files fichiers)
    python scripts/compress_recordings.py --apply --only-grids # seulement les vidéos « grille »
Variables : S3_* du .env (comme l'API) ; ffmpeg/ffprobe trouvés dans le PATH, sinon --ffmpeg / CEI_FFMPEG.
"""
import argparse, fcntl, json, os, shutil, subprocess, sys, tempfile, time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MARK = 'cei-optimized'


def s3_client(endpoint=None):
    import boto3
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))
    except Exception:
        pass
    ep = endpoint or os.environ.get('S3_ENDPOINT')
    cl = boto3.client('s3', endpoint_url=ep, aws_access_key_id=os.environ['S3_KEY_ID'],
                      aws_secret_access_key=os.environ['S3_KEY_SECRET'], region_name=os.environ.get('S3_REGION', 'us-east-1'),
                      config=boto3.session.Config(s3={'addressing_style': 'path'}, retries={'max_attempts': 3}))
    return cl, os.environ.get('S3_BUCKET', 'livekit-recordings')


def probe(ffprobe, path):
    out = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration:stream=codec_type,codec_name',
                          '-of', 'json', path], capture_output=True, text=True, timeout=120)
    j = json.loads(out.stdout or '{}')
    return float((j.get('format') or {}).get('duration') or 0), {s.get('codec_type') for s in j.get('streams', [])}


def exam_running():
    """Vrai si un examen est en cours (la machine doit rester disponible pour les étudiants)."""
    try:
        from models import get_session, OnlineExam, ExamStatus
        s = get_session()
        try:
            return s.query(OnlineExam.id).filter(OnlineExam.status == ExamStatus.ACTIVE).first() is not None
        finally:
            s.close()
    except Exception as e:
        print(f'[garde] état des examens illisible ({e}) : par prudence, rien n\'est traité (--no-exam-guard pour forcer)')
        return True


def encode(ffmpeg, src, dst, a):
    cmd = ['nice', '-n', '19', ffmpeg, '-hide_banner', '-v', 'error', '-y', '-i', src,
           '-map', '0:v:0', '-map', '0:a:0?',
           '-c:v', 'libx264', '-preset', a.preset, '-crf', str(a.crf), '-maxrate', f'{a.maxrate}k', '-bufsize', f'{a.maxrate * 2}k',
           '-pix_fmt', 'yuv420p', '-threads', str(a.threads),
           '-c:a', 'aac', '-b:a', f'{a.audio_kbps}k', '-ac', '1',
           '-movflags', '+faststart', dst]
    return subprocess.run(cmd, capture_output=True, text=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--apply', action='store_true', help='agir (sinon simulation)')
    ap.add_argument('--prefix', default='recordings/', help='dossier S3 à parcourir')
    ap.add_argument('--only-grids', action='store_true', help='seulement les vidéos « grille » (grille-*.mp4)')
    ap.add_argument('--min-age', type=int, default=10, help='ignorer les fichiers plus récents que N minutes (défaut 10)')
    ap.add_argument('--max-files', type=int, default=50, help='nombre maximal de fichiers par passage (défaut 50)')
    ap.add_argument('--crf', type=int, default=28, help='qualité x264 : plus haut = plus petit (défaut 28)')
    ap.add_argument('--maxrate', type=int, default=1200, help='plafond de débit vidéo kb/s (défaut 1200)')
    ap.add_argument('--preset', default='slow')
    ap.add_argument('--audio-kbps', type=int, default=40)
    ap.add_argument('--threads', type=int, default=4)
    ap.add_argument('--endpoint', default=None, help='point d\'accès S3 (défaut : S3_ENDPOINT du .env)')
    ap.add_argument('--ffmpeg', default=os.environ.get('CEI_FFMPEG') or shutil.which('ffmpeg'))
    ap.add_argument('--ffprobe', default=os.environ.get('CEI_FFPROBE') or shutil.which('ffprobe'))
    ap.add_argument('--no-exam-guard', action='store_true')
    ap.add_argument('--workdir', default=None)
    a = ap.parse_args()

    if a.apply and not (a.ffmpeg and a.ffprobe):
        sys.exit('ffmpeg/ffprobe introuvables (PATH, --ffmpeg/--ffprobe ou CEI_FFMPEG/CEI_FFPROBE).')
    lock = open('/tmp/cei-compress-recordings.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit('Un autre traitement est déjà en cours.')
    if a.apply and not a.no_exam_guard and exam_running():
        sys.exit('Un examen est en cours : traitement reporté.')

    cl, bucket = s3_client(a.endpoint)
    now = datetime.now(timezone.utc)
    todo = []
    for pg in cl.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix=a.prefix):
        for o in pg.get('Contents', []):
            k = o['Key']
            if not k.endswith('.mp4') or o['Size'] == 0:
                continue
            if a.only_grids and '/grille-' not in k:
                continue
            if (now - o['LastModified']).total_seconds() < a.min_age * 60:
                continue
            todo.append((o['Size'], k))
    # Les plus gros d'abord : c'est là que se trouve le gain.
    todo.sort(reverse=True)
    pending = []
    for size, k in todo:
        try:
            if cl.head_object(Bucket=bucket, Key=k).get('Metadata', {}).get(MARK):
                continue
        except Exception:
            continue
        pending.append((size, k))
    total = sum(s for s, _ in pending)
    print(f'{len(pending)} fichier(s) à optimiser ({total / 2**20:.0f} Mo)' + ('' if a.apply else '  [simulation : rien n\'est modifié]'))
    if not a.apply:
        for size, k in pending[:20]:
            print(f'  {size / 2**20:8.1f} Mo  {k}')
        return

    work = tempfile.mkdtemp(prefix='cei-compress-', dir=a.workdir)
    before = after = done = kept = failed = 0
    try:
        for size, k in pending[:a.max_files]:
            src, dst = os.path.join(work, 'in.mp4'), os.path.join(work, 'out.mp4')
            t0 = time.time()
            try:
                cl.download_file(bucket, k, src)
                d_in, st_in = probe(a.ffprobe, src)
                r = encode(a.ffmpeg, src, dst, a)
                if r.returncode != 0 or not os.path.exists(dst):
                    raise RuntimeError('ffmpeg : ' + (r.stderr or '')[-200:])
                d_out, st_out = probe(a.ffprobe, dst)
                chk = subprocess.run([a.ffmpeg, '-v', 'error', '-i', dst, '-f', 'null', '-'], capture_output=True, text=True)
                new = os.path.getsize(dst)
                ok = ('video' in st_out and d_in > 0 and abs(d_out - d_in) <= max(2.0, d_in * 0.02)
                      and ('audio' in st_out or 'audio' not in st_in) and not chk.stderr.strip())
                if ok and new <= size * 0.9:
                    cl.upload_file(dst, bucket, k, ExtraArgs={'ContentType': 'video/mp4', 'Metadata': {
                        MARK: '1', 'cei-original-bytes': str(size), 'cei-optimized-at': now.strftime('%Y%m%d%H%M%S')}})
                    before += size; after += new; done += 1
                    print(f'  ✔ {k}  {size / 2**20:.1f} → {new / 2**20:.1f} Mo  (-{100 - 100 * new / size:.0f} %)  {time.time() - t0:.0f} s')
                else:
                    # Original conservé : on le marque pour ne pas le retraiter à chaque passage.
                    cl.copy_object(Bucket=bucket, Key=k, CopySource={'Bucket': bucket, 'Key': k}, MetadataDirective='REPLACE',
                                   ContentType='video/mp4', Metadata={MARK: '1', 'cei-kept': 'no-gain' if ok else 'check-failed'})
                    kept += 1
                    print(f'  = {k}  conservé ({"gain < 10 %" if ok else "contrôle non concluant"})')
            except Exception as e:
                failed += 1
                print(f'  ✘ {k}  {str(e)[:160]}')
            finally:
                for p in (src, dst):
                    if os.path.exists(p):
                        os.remove(p)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f'Terminé : {done} optimisé(s), {kept} conservé(s), {failed} en erreur ; '
          f'{before / 2**20:.0f} → {after / 2**20:.0f} Mo' + (f' (économie {(before - after) / 2**20:.0f} Mo)' if done else ''))


if __name__ == '__main__':
    main()
