"""La mediabox garde les fichiers personnels (vus.tsv, notes.tsv) et sert le site.
KINO_DISTANT=root@mediabox:/opt/kino ; sans lui, tout reste local."""

import subprocess
from pathlib import Path

# Une connexion morte (Mac en veille, réseau coupé) est abandonnée au bout d'une minute
# environ au lieu de bloquer la synchro des heures durant.
SSH = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
       "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]
# Filet de sécurité si une commande reste bloquée malgré tout ; sous l'heure, pour ne pas
# chevaucher la synchro suivante.
DELAI_MAX = 50 * 60  # secondes


def _lancer(commande):
    try:
        resultat = subprocess.run(commande, capture_output=True, text=True, timeout=DELAI_MAX)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"{commande[0]} abandonné après {DELAI_MAX // 60} min")
    if resultat.returncode != 0:
        raise SystemExit(f"{commande[0]} a échoué : {resultat.stderr.strip() or resultat.returncode}")


def rapatrier(config, chemins, lancer=_lancer):
    """Remplace les copies locales par celles de la mediabox, qui font foi."""
    if config.distant:
        for chemin in chemins:
            lancer(["scp", "-q", *SSH, f"{config.distant}/{Path(chemin).name}", str(chemin)])


def renvoyer(config, chemin, lancer=_lancer):
    if config.distant:
        lancer(["scp", "-q", *SSH, str(chemin), f"{config.distant}/{Path(chemin).name}"])


def publier(config, dossier, lancer=_lancer):
    """Recopie le site sur la mediabox, puis le code du serveur qui le sert et note les
    films marqués vus (kino.serveur) ; ne transfère que ce qui a changé."""
    if config.distant:
        rsync = ["rsync", "-a", "--delete", "--checksum", "--timeout=120", "-e", " ".join(["ssh", *SSH])]
        lancer([*rsync, f"{dossier}/", f"{config.distant}/site/"])
        lancer([*rsync, "--exclude", "__pycache__", f"{Path(__file__).parent}/", f"{config.distant}/kino/"])
        hote = config.distant.split(":")[0]
        # Redémarre le serveur s'il est installé (mediabox/kino.service) ; sinon, rien à faire.
        lancer(["ssh", *SSH, hote,
                "! systemctl is-enabled -q kino 2>/dev/null || systemctl restart kino"])
