"""Bulle vocale : un seul processus partagé par toutes les conversations Claude Code.

- Reçoit les textes (POST /parler sur http://127.0.0.1:47321) et les met dans UNE file d'attente :
  les messages passent l'un après l'autre, jamais deux voix en même temps.
- Génère l'audio avec Kokoro, sur le CPU. Le modèle et la voix sont téléchargés une seule fois depuis Hugging Face,
  puis tout tourne hors ligne.
- Affiche une petite bulle toujours au premier plan : une barre, et dessous un orbe lumineux avec des arcs et des
  points (vraie transparence par pixel) qui réagit à la voix.
- Un texte (ou un fichier .txt / .md) glissé-déposé sur l'orbe est lu à voix haute tel quel, à la suite de la file.
- Garde les audios dans ./audio pour pouvoir les réécouter ; un ancien audio n'est supprimé que s'il a été écouté
  en entier, et seulement quand un nouvel audio arrive. Tout est noté dans ./audio/historique.json.

Lancement manuel (normalement c'est vocal_mcp.py qui le démarre) :
    .venv\\Scripts\\pythonw.exe bulle.py
"""
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
import winsound
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rendu_anneau import Orbe

ICI = Path(__file__).resolve().parent
AUDIO = ICI / "audio"
HISTO = AUDIO / "historique.json"
PORT = int(os.environ.get("VOCAL_PORT", "47321"))
VOIX = os.environ.get("VOCAL_VOIX", "ff_siwis")
VITESSE = float(os.environ.get("VOCAL_VITESSE", "1.1"))
SR = 24000
IMAGES_PAR_S = 60


def modele_en_cache():
    """Vrai si le modèle Kokoro et la voix choisie sont déjà dans le cache Hugging Face local."""
    racine = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface")
    hub = Path(os.environ.get("HF_HUB_CACHE") or racine / "hub")
    snap = hub / "models--hexgrad--Kokoro-82M" / "snapshots"
    return any((s / "kokoro-v1_0.pth").exists() and (s / "voices" / f"{VOIX}.pt").exists() for s in snap.glob("*"))


if modele_en_cache():  # déjà téléchargés : plus rien ne part sur Internet
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

verrou = threading.Lock()
nouveau_texte = threading.Event()
messages = []        # dicts : id, texte, origine, etat, fichier, cree, duree...
enveloppes = {}      # id -> volume de la voix, IMAGES_PAR_S valeurs par seconde
demandes = {"montrer": False, "stop": False}


def journal(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def sauver():
    AUDIO.mkdir(exist_ok=True)
    HISTO.write_text(json.dumps(messages[-200:], ensure_ascii=False, indent=1), encoding="utf-8")


def charger():
    global messages
    if HISTO.exists():
        try:
            messages = json.loads(HISTO.read_text(encoding="utf-8"))
        except ValueError:
            messages = []
    for m in messages:  # un redémarrage interrompt ce qui était en cours
        if m["etat"] in ("en_attente", "generation"):
            m["etat"] = "abandonne"
        elif m["etat"] == "en_lecture":
            m["etat"] = "interrompu"


def nettoyer(garder_id):
    """Supprime les fichiers des messages écoutés en entier, sauf celui qui vient d'être généré."""
    for m in messages:
        if m["id"] != garder_id and m["etat"] == "ecoute" and m.get("fichier"):
            f = AUDIO / m["fichier"]
            if f.exists():
                f.unlink()
            m["fichier"] = None
            m["supprime_le"] = datetime.now().isoformat(timespec="seconds")


def enveloppe(audio):
    import numpy as np
    pas = SR // IMAGES_PAR_S
    n = len(audio) // pas
    rms = np.sqrt((audio[:n * pas].reshape(n, pas) ** 2).mean(1))
    ref = float(np.percentile(rms, 95)) or 1.0
    return np.clip(rms / ref, 0, 1.2).round(3).tolist()


def enveloppe_fichier(m):
    if m["id"] not in enveloppes:
        import soundfile as sf
        audio, _ = sf.read(AUDIO / m["fichier"], dtype="float32")
        enveloppes[m["id"]] = enveloppe(audio)
    return enveloppes[m["id"]]


def cle_conversation(m):
    return m.get("conversation") or m.get("origine") or ""


def nom_conversation(m):
    if m.get("sujet"):
        return m["sujet"]
    dossier = Path(m.get("origine") or "").name
    return f"le dossier {dossier}" if dossier else "une autre conversation"


def annonce(m):
    """Phrase dite avant le message quand la voix passe d'une conversation à une autre (None sinon)."""
    if m.get("origine") == DEPOT:   # texte déposé sur l'orbe : on le lit tel quel, sans présentation
        return None
    i = messages.index(m)
    avant = next((x for x in reversed(messages[:i]) if x["etat"] not in ("abandonne", "erreur")), None)
    if avant is not None and cle_conversation(avant) == cle_conversation(m):
        return None
    return f"Ici, la conversation sur {nom_conversation(m)}."


def generateur():
    """Thread : génère les audios dans l'ordre d'arrivée."""
    import numpy as np
    import soundfile as sf
    from kokoro import KPipeline
    pipe = KPipeline(lang_code="f", repo_id="hexgrad/Kokoro-82M")
    journal(f"Kokoro prêt (voix {VOIX}, vitesse {VITESSE})")
    while True:
        nouveau_texte.wait()
        with verrou:
            m = next((x for x in messages if x["etat"] == "en_attente"), None)
            if m is None:
                nouveau_texte.clear()
                continue
            m["etat"] = "generation"
            m["annonce"] = annonce(m)
        try:
            dit = f"{m['annonce']} {m['texte']}" if m["annonce"] else m["texte"]
            morceaux = [np.asarray(a, dtype=np.float32) for _, _, a in pipe(dit, voice=VOIX, speed=VITESSE)]
            audio = np.concatenate(morceaux) if morceaux else np.zeros(SR // 4, np.float32)
            audio = np.concatenate([audio, np.zeros(int(0.3 * SR), np.float32)])
            nom = f"{m['id']}.wav"
            sf.write(AUDIO / nom, audio, SR, subtype="PCM_16")
            enveloppes[m["id"]] = enveloppe(audio)
            with verrou:
                m["fichier"], m["etat"], m["duree"] = nom, "pret", round(len(audio) / SR, 1)
                nettoyer(m["id"])
                sauver()
            journal(f"Prêt : {m['id']} ({m['duree']} s)")
        except Exception as e:  # noqa: BLE001
            with verrou:
                m["etat"], m["erreur"] = "erreur", str(e)
                sauver()
            journal(f"Erreur de synthèse : {e}")


DEPOT = "depot"   # origine des textes glissés-déposés sur l'orbe


def ajouter(texte, sujet="", origine="", conversation=""):
    """Met un texte dans la file d'attente ; renvoie (id, position dans la file)."""
    with verrou:
        mid = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        messages.append({"id": mid, "texte": texte, "sujet": sujet, "origine": origine,
                         "conversation": conversation, "etat": "en_attente", "fichier": None,
                         "cree": datetime.now().isoformat(timespec="seconds")})
        position = sum(m["etat"] in ("en_attente", "generation", "pret", "en_lecture") for m in messages)
        sauver()
    nouveau_texte.set()
    demandes["montrer"] = True
    return mid, position


# ---------- HTTP (utilisé par vocal_mcp.py) ----------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envoyer(self, code, donnees):
        corps = json.dumps(donnees, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        if self.path == "/etat":
            with verrou:
                attente = sum(m["etat"] in ("en_attente", "generation", "pret") for m in messages)
            return self.envoyer(200, {"ok": True, "attente": attente})
        self.envoyer(404, {"erreur": "inconnu"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        d = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/parler":
            texte = (d.get("texte") or "").strip()
            if not texte:
                return self.envoyer(400, {"erreur": "texte vide"})
            mid, position = ajouter(texte, (d.get("sujet") or "").strip(), d.get("origine", ""),
                                    d.get("conversation", ""))
            return self.envoyer(200, {"ok": True, "id": mid, "position": position})
        if self.path == "/stop":  # coupe la voix en cours (la suite de la file continue ensuite)
            demandes["stop"] = True
            return self.envoyer(200, {"ok": True})
        self.envoyer(404, {"erreur": "inconnu"})


# ---------- fenêtre ----------

BARRE, TEXTE, ACCENT = "#0d1218", "#9fb3c8", "#5fe3ff"


class _Melange(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte),
                ("format", ctypes.c_ubyte)]


class _EnteteBmp(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


class FenetreAlpha:
    """Fenêtre Windows « superposée » : chaque pixel a sa propre transparence, donc la lueur se fond
    proprement sur n'importe quel fond, et les clics passent à travers les zones vides."""

    def __init__(self, fenetre, l, h):
        from ctypes import wintypes as w
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        vp = ctypes.c_void_p
        u.GetDC.restype, u.GetDC.argtypes = vp, [vp]
        u.GetWindowLongW.argtypes = [vp, ctypes.c_int]
        u.SetWindowLongW.argtypes = [vp, ctypes.c_int, ctypes.c_long]
        u.UpdateLayeredWindow.argtypes = [vp, vp, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE), vp,
                                          ctypes.POINTER(w.POINT), ctypes.c_uint32, ctypes.POINTER(_Melange),
                                          ctypes.c_uint32]
        g.CreateCompatibleDC.restype, g.CreateCompatibleDC.argtypes = vp, [vp]
        g.CreateDIBSection.restype = vp
        g.CreateDIBSection.argtypes = [vp, ctypes.POINTER(_EnteteBmp), ctypes.c_uint, ctypes.POINTER(vp), vp,
                                       ctypes.c_uint32]
        g.SelectObject.restype, g.SelectObject.argtypes = vp, [vp, vp]
        fenetre.update_idletasks()
        self.hwnd = vp(int(fenetre.wm_frame(), 16))
        u.SetWindowLongW(self.hwnd, -20, u.GetWindowLongW(self.hwnd, -20) | 0x80000)  # WS_EX_LAYERED
        self.ecran = u.GetDC(None)
        self.mem = g.CreateCompatibleDC(self.ecran)
        entete = _EnteteBmp(40, l, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = vp()
        g.SelectObject(self.mem, g.CreateDIBSection(self.ecran, ctypes.byref(entete), 0, ctypes.byref(self.bits),
                                                    None, 0))
        self.u, self.taille, self.nb = u, w.SIZE(l, h), l * h * 4
        self.origine, self.melange = w.POINT(0, 0), _Melange(0, 0, 255, 1)  # AC_SRC_OVER, AC_SRC_ALPHA

    def afficher(self, bgra):
        ctypes.memmove(self.bits, bgra.ctypes.data, self.nb)
        self.u.UpdateLayeredWindow(self.hwnd, self.ecran, None, ctypes.byref(self.taille), self.mem,
                                   ctypes.byref(self.origine), 0, ctypes.byref(self.melange), 2)  # ULW_ALPHA


class Bulle:
    def __init__(self, cachee):
        self.root = r = tk.Tk()
        self.s = s = r.winfo_fpixels("1i") / 96   # échelle de l'écran (fenêtre nette, pas pixelisée)
        self.orbe = Orbe(int(320 * s))
        self.L = self.orbe.l
        self.hb = int(30 * s)

        # barre du haut (fenêtre opaque)
        r.overrideredirect(True)                     # pas de cadre Windows ni d'icône dans la barre des tâches
        r.attributes("-topmost", True)
        police = ("Segoe UI", 9)
        barre = tk.Frame(r, bg=BARRE, height=self.hb, width=self.L)
        barre.pack(fill="both", expand=True)
        barre.pack_propagate(False)
        self.titre = tk.Label(barre, text="◉  Claude", bg=BARRE, fg=ACCENT, font=("Segoe UI Semibold", 9))
        self.titre.pack(side="left", padx=(int(10 * s), int(6 * s)))
        self.etat = tk.Label(barre, text="Au repos", bg=BARRE, fg=TEXTE, font=police)
        self.etat.pack(side="left")
        for texte, action in (("✕", self.cacher), ("■", self.couper), ("↻", self.rejouer)):
            b = tk.Label(barre, text=texte, bg=BARRE, fg=TEXTE, font=("Segoe UI Symbol", 10), cursor="hand2")
            b.pack(side="right", padx=int(6 * s))
            b.bind("<Button-1>", lambda e, a=action: a())
            b.bind("<Enter>", lambda e, w=b: w.configure(fg=ACCENT))
            b.bind("<Leave>", lambda e, w=b: w.configure(fg=TEXTE))
        for w in (barre, self.titre, self.etat):  # déplacer la bulle en tirant la barre
            w.bind("<ButtonPress-1>", self.prendre)
            w.bind("<B1-Motion>", self.tirer)

        # orbe (fenêtre transparente pixel par pixel, collée sous la barre)
        self.fen_orbe = tk.Toplevel(r)
        self.fen_orbe.overrideredirect(True)
        self.fen_orbe.attributes("-topmost", True)
        x = r.winfo_screenwidth() - self.L - int(24 * s)
        y = r.winfo_screenheight() - self.L - self.hb - int(60 * s)
        self.placer(x, y)
        self.alpha = FenetreAlpha(self.fen_orbe, self.L, self.L)
        self.activer_depot()

        self.actuel = None     # (message, début, durée, enveloppe)
        self.niveau = 0.0
        self.t0 = time.monotonic()
        if cachee:
            self.cacher()
        r.after(16, self.image)

    def placer(self, x, y):
        self.root.geometry(f"{self.L}x{self.hb}+{x}+{y}")
        self.fen_orbe.geometry(f"{self.L}x{self.L}+{x}+{y + self.hb}")

    # --- dessin ---
    def image(self):
        attente = 1000 // 15   # au repos : 15 images par seconde suffisent
        try:
            self.lecture()
            if self.root.state() != "withdrawn":
                cible = 0.0
                if self.actuel:
                    m, debut, duree, env = self.actuel
                    k = int((time.monotonic() - debut) * IMAGES_PAR_S)
                    cible = env[k] if 0 <= k < len(env) else 0.0
                    attente = 1000 // 30
                self.niveau += (cible - self.niveau) * (0.2 if cible > self.niveau else 0.07)
                img = self.orbe.image(time.monotonic() - self.t0, min(self.niveau, 1.0), self.actuel is not None)
                self.alpha.afficher(img)
        except Exception as e:  # noqa: BLE001
            journal(f"Erreur d'affichage : {e}")
        self.root.after(attente, self.image)

    # --- file d'attente et lecture ---
    def lecture(self):
        if demandes["montrer"]:
            demandes["montrer"] = False
            self.root.deiconify()
            self.fen_orbe.deiconify()
            self.root.attributes("-topmost", True)
            self.fen_orbe.attributes("-topmost", True)
        if demandes["stop"]:
            demandes["stop"] = False
            self.couper()
        if self.actuel:
            m, debut, duree, _ = self.actuel
            if time.monotonic() - debut >= duree:
                self.terminer(True)
            return
        with verrou:
            m = next((x for x in messages if x["etat"] == "pret"), None)
            attente = any(x["etat"] in ("en_attente", "generation") for x in messages)
            if m:
                m["etat"] = "en_lecture"
                sauver()
        if not m:
            self.etat.configure(text="Prépare sa réponse…" if attente else "Au repos")
            return
        try:
            env = enveloppe_fichier(m)
            winsound.PlaySound(str(AUDIO / m["fichier"]), winsound.SND_FILENAME | winsound.SND_ASYNC
                               | winsound.SND_NODEFAULT)
            self.actuel = (m, time.monotonic(), len(env) / IMAGES_PAR_S, env)
            nom = nom_conversation(m)
            self.etat.configure(text=nom[:30] + ("…" if len(nom) > 30 else ""))
        except Exception as e:  # noqa: BLE001
            journal(f"Erreur de lecture : {e}")
            with verrou:
                m["etat"], m["erreur"] = "erreur", str(e)
                sauver()

    def terminer(self, complet):
        m = self.actuel[0]
        self.actuel = None
        with verrou:
            m["etat"] = "ecoute" if complet else "interrompu"
            if complet:
                m["ecoute_le"] = datetime.now().isoformat(timespec="seconds")
            sauver()
        self.etat.configure(text="Au repos")

    def couper(self):
        if self.actuel:
            winsound.PlaySound(None, 0)
            self.terminer(False)

    def rejouer(self):
        if self.actuel:
            return
        with verrou:
            m = next((x for x in reversed(messages) if x.get("fichier") and x["etat"] in ("ecoute", "interrompu")), None)
            if m:
                m["etat"] = "pret"

    def cacher(self):
        self.couper()
        self.root.withdraw()
        self.fen_orbe.withdraw()

    # --- glisser-déposer de texte sur l'orbe ---
    def activer_depot(self):
        try:
            from tkinterdnd2 import DND_FILES, DND_TEXT, TkinterDnD
            TkinterDnD._require(self.root)
            self.fen_orbe.drop_target_register(DND_TEXT, DND_FILES)
        except Exception as e:  # noqa: BLE001  (bibliothèque absente : la bulle marche sans le dépôt)
            journal(f"Glisser-déposer indisponible : {e}")
            return
        self.fen_orbe.dnd_bind("<<DropEnter>>", self.survol)
        self.fen_orbe.dnd_bind("<<DropPosition>>", lambda e: e.action)
        self.fen_orbe.dnd_bind("<<DropLeave>>", self.fin_survol)
        self.fen_orbe.dnd_bind("<<Drop>>", self.depot)

    def survol(self, e):
        self.etat_avant = self.etat.cget("text")
        self.etat.configure(text="Lâchez pour lire", fg=ACCENT)
        return e.action

    def fin_survol(self, e=None):
        self.etat.configure(text=getattr(self, "etat_avant", "Au repos"), fg=TEXTE)
        return getattr(e, "action", None)

    def depot(self, e):
        self.fin_survol()
        texte = e.data or ""
        if any(k in (e.type or "").lower() for k in ("file", "hdrop")):   # fichiers : les .txt / .md, dans l'ordre
            morceaux = []
            for f in self.root.tk.splitlist(texte):
                f = Path(f)
                if f.suffix.lower() in (".txt", ".md"):
                    try:
                        morceaux.append(f.read_text(encoding="utf-8", errors="replace"))
                    except OSError as err:
                        journal(f"Fichier déposé illisible : {err}")
            texte = "\n\n".join(morceaux)
        texte = texte.strip()
        if not texte:
            journal("Dépôt ignoré : pas de texte lisible.")
            return e.action
        mid, position = ajouter(texte, "le texte déposé", DEPOT, DEPOT)
        journal(f"Texte déposé : {mid} ({len(texte)} caractères, position {position})")
        return e.action

    # --- déplacement ---
    def prendre(self, e):
        self.dx, self.dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()

    def tirer(self, e):
        self.placer(e.x_root - self.dx, e.y_root - self.dy)


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # rendu net sur les écrans mis à l'échelle
    except Exception:  # noqa: BLE001
        pass
    AUDIO.mkdir(exist_ok=True)
    try:
        serveur = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        journal("Une bulle tourne déjà sur ce port : rien à faire.")
        return
    charger()
    sauver()
    threading.Thread(target=generateur, daemon=True).start()
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    journal(f"Bulle vocale sur http://127.0.0.1:{PORT}/")
    Bulle(cachee="--sans-fenetre" in sys.argv).root.mainloop()


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw : pas de console, on écrit le journal dans un fichier
        AUDIO.mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(AUDIO / "bulle.log", "a", encoding="utf-8", buffering=1)
    main()
