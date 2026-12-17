#!/usr/bin/env python3
"""Enregistre le résultat du « Test depuis chez moi » envoyé par la page des chaînes.

La page ouvre un ticket GitHub (issue) contenant un bloc JSON :
    {"ko": ["Nom de chaîne", ...], "ok": 42}
Le workflow « Enregistrer le test depuis chez moi » appelle ce script avec le
texte du ticket dans la variable CORPS. Le script écrit pays.json, que la
construction du site utilise pour retirer les chaînes qui ne passent pas.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import iptv  # noqa: E402


def lire_resultat(corps: str) -> dict:
    bloc = re.search(r"```json\s*(\{.*?\})\s*```", corps or "", re.S)
    if not bloc:
        raise ValueError("Aucun bloc JSON dans le ticket.")
    donnees = json.loads(bloc.group(1))
    if not isinstance(donnees.get("ko"), list):
        raise ValueError("Liste « ko » absente.")
    return donnees


def enregistrer(corps: str, config: dict, sortie: Path, maintenant: datetime.datetime | None = None) -> dict:
    donnees = lire_resultat(corps)
    connues = {c["nom"] for g in config["groupes"] for c in g["chaines"]}
    connues |= {m["nom"] for m in config.get("manuelles", [])}
    ko = sorted({n for n in donnees["ko"] if isinstance(n, str) and n in connues})
    if len(ko) > 0.8 * len(connues):
        raise ValueError(f"{len(ko)} chaînes sur {len(connues)} en échec : test probablement faussé, rien n'est changé.")
    maintenant = maintenant or datetime.datetime.now(datetime.timezone.utc)
    resultat = {"date": maintenant.strftime("%Y-%m-%d %H:%M UTC"), "ko": ko}
    sortie.write_text(json.dumps(resultat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return resultat


if __name__ == "__main__":
    r = enregistrer(os.environ.get("CORPS", ""), iptv.lire_config(), iptv.PAYS)
    print(f"{len(r['ko'])} chaînes ne passent pas depuis chez vous : {', '.join(r['ko']) or 'aucune'}")
