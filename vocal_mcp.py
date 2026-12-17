"""Serveur MCP « vocal » (stdio, bibliothèque standard uniquement).

Chaque conversation Claude Code lance son propre exemplaire de ce petit script. Il ne fait qu'une chose :
transmettre le texte à la bulle vocale (bulle.py), unique et partagée, qui gère la file d'attente, Kokoro et la fenêtre.
Si la bulle ne tourne pas encore, il la démarre.

Outil exposé : parler(texte)
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ICI = Path(__file__).resolve().parent
PORT = int(os.environ.get("VOCAL_PORT", "47321"))
URL = f"http://127.0.0.1:{PORT}"
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
CONVERSATION = f"{os.getpid()}-{int(time.time())}"  # un exemplaire de ce script = une conversation

OUTIL = {
    "name": "parler",
    "description": ("Dit le texte à voix haute à l'utilisateur (voix française locale) et anime la bulle vocale. "
                    "Donner un résumé oral court et naturel, en français, sans code, chemins, tableaux ni markdown. "
                    "Retourne tout de suite : la lecture se fait en arrière-plan, dans une file partagée entre conversations."),
    "inputSchema": {
        "type": "object",
        "properties": {
            "texte": {"type": "string", "description": "Ce qu'il faut dire, en phrases parlées."},
            "sujet": {"type": "string", "description": (
                "Sujet de la conversation en quelques mots, toujours le même d'un appel à l'autre, par exemple "
                "« la gestion de la voix » ou « l'écran de YouTube ». Il est annoncé quand la voix passe d'une "
                "conversation à une autre.")},
        },
        "required": ["texte", "sujet"],
    },
}


def http(chemin, donnees=None, delai=3):
    req = urllib.request.Request(URL + chemin, data=None if donnees is None else json.dumps(donnees).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.loads(r.read())


def bulle_active():
    try:
        return http("/etat", delai=1).get("ok")
    except Exception:  # noqa: BLE001
        return False


def demarrer_bulle():
    exe = PYTHONW if PYTHONW.exists() else Path(sys.executable)
    subprocess.Popen([str(exe), str(ICI / "bulle.py")], cwd=str(ICI), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x00000008 | 0x00000200 | 0x08000000)  # DETACHED, NEW_GROUP, NO_WINDOW
    for _ in range(60):
        time.sleep(0.5)
        if bulle_active():
            return True
    return False


def parler(texte, sujet):
    if not bulle_active() and not demarrer_bulle():
        return "La bulle vocale n'a pas pu démarrer (voir audio/bulle.log dans le dossier de l'outil)."
    r = http("/parler", {"texte": texte, "sujet": sujet, "origine": os.getcwd(), "conversation": CONVERSATION})
    pos = r.get("position", 1)
    return "Message envoyé à la voix." + (f" Il passera en position {pos} dans la file." if pos > 1 else "")


def repondre(id_, resultat=None, erreur=None):
    msg = {"jsonrpc": "2.0", "id": id_}
    if erreur:
        msg["error"] = {"code": -32601, "message": erreur}
    else:
        msg["result"] = resultat
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for ligne in sys.stdin.buffer:
        ligne = ligne.decode("utf-8").strip()
        if not ligne:
            continue
        try:
            req = json.loads(ligne)
        except ValueError:
            continue
        methode, id_ = req.get("method"), req.get("id")
        if id_ is None:  # notification : pas de réponse
            continue
        if methode == "initialize":
            version = req.get("params", {}).get("protocolVersion", "2024-11-05")
            repondre(id_, {"protocolVersion": version, "capabilities": {"tools": {}},
                           "serverInfo": {"name": "vocal", "version": "1.0"}})
        elif methode == "ping":
            repondre(id_, {})
        elif methode == "tools/list":
            repondre(id_, {"tools": [OUTIL]})
        elif methode == "tools/call":
            p = req.get("params", {})
            if p.get("name") != "parler":
                repondre(id_, erreur="Outil inconnu")
                continue
            try:
                args = p.get("arguments") or {}
                texte, sujet = args.get("texte", "").strip(), args.get("sujet", "").strip()
                res, err = (parler(texte, sujet), False) if texte else ("Texte vide : rien à dire.", True)
            except Exception as e:  # noqa: BLE001
                res, err = f"Erreur de la voix : {e}", True
            repondre(id_, {"content": [{"type": "text", "text": res}], "isError": err})
        else:
            repondre(id_, erreur=f"Méthode non prise en charge : {methode}")


if __name__ == "__main__":
    main()
