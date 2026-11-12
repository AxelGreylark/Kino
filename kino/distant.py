"""La mediabox garde les fichiers personnels (vus.tsv, notes.tsv) et sert le site.
KINO_DISTANT=root@mediabox:/opt/kino ; sans lui, tout reste local."""

import subprocess
from pathlib import Path


def _lancer(commande):
    resultat = subprocess.run(commande, capture_output=True, text=True)
    if resultat.returncode != 0:
        raise SystemExit(f"{commande[0]} a échoué : {resultat.stderr.strip() or resultat.returncode}")


def rapatrier(config, chemins, lancer=_lancer):
    """Remplace les copies locales par celles de la mediabox, qui font foi."""
    if config.distant:
        for chemin in chemins:
            lancer(["scp", "-q", "-o", "BatchMode=yes", f"{config.distant}/{Path(chemin).name}", str(chemin)])


def renvoyer(config, chemin, lancer=_lancer):
    if config.distant:
        lancer(["scp", "-q", "-o", "BatchMode=yes", str(chemin), f"{config.distant}/{Path(chemin).name}"])


def publier(config, dossier, lancer=_lancer):
    """Recopie le site sur la mediabox ; ne transfère que ce qui a changé."""
    if config.distant:
        lancer(["rsync", "-a", "--delete", "--checksum", "-e", "ssh -o BatchMode=yes",
                f"{dossier}/", f"{config.distant}/site/"])
