# Claude vocal

Claude Code vous lit un court résumé oral de ses réponses, en français. Pendant qu'il parle, une petite bulle (un orbe lumineux entouré d'arcs et de points) réagit à la voix.
Vous pouvez aussi glisser n'importe quel texte sur l'orbe pour qu'il soit lu à voix haute.

La synthèse vocale tourne en local avec [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), sur le CPU. Aucun texte n'est envoyé sur Internet.

Fonctionne sous **Windows** (10 ou 11), avec Python 3.10 ou plus récent.

<p align="center">
  <img src="Video/AuRepos.gif" alt="La bulle au repos : l'orbe lumineux tourne doucement" width="300">
</p>

<p align="center"><em>La bulle au repos.</em></p>

<p align="center">
  <img src="Video/TextToSpeechLive.gif" alt="Un paragraphe sélectionné sur une page web est glissé sur l'orbe, qui s'anime en le lisant" width="860">
</p>

<p align="center"><em>Un texte glissé depuis une page web sur l'orbe, puis lu à voix haute.
<a href="Video/TextToSpeechLive.mp4">Voir la vidéo avec le son</a>.</em></p>

## Fichiers

- `vocal_mcp.py` : le serveur MCP « vocal », qui fournit l'outil `parler(texte, sujet)`. Chaque conversation Claude Code en lance un exemplaire. Il n'utilise que la bibliothèque standard.
- `bulle.py` : la bulle, en un seul exemplaire partagé par toutes les conversations. Elle tient la file d'attente, appelle Kokoro, joue l'audio, affiche la fenêtre et reçoit les textes glissés-déposés sur l'orbe.
- `rendu_anneau.py` : le dessin de l'orbe, avec une vraie transparence pixel par pixel.
- `audio/` : créé à l'usage. Il contient les audios générés, `historique.json` (ce qui a été dit et écouté) et `bulle.log`.

## Ce qui est téléchargé, et quand

Le dépôt ne contient que du code, quelques dizaines de Ko. Le modèle et la voix ne sont pas dedans.

- `pip install` installe Kokoro et ses dépendances, dont PyTorch (quelques centaines de Mo), ainsi que `tkinterdnd2` (quelques Mo) pour le glisser-déposer.
- Au premier message, Kokoro télécharge depuis Hugging Face son modèle (environ 330 Mo) et la voix française `ff_siwis` (environ 0,5 Mo), une seule fois.
- Ensuite, la bulle détecte que tout est en cache et passe hors ligne : plus rien ne sort de la machine.

## Installation

1. Cloner le dépôt et créer un environnement Python :

   ```powershell
   git clone https://github.com/zPandoraStudio/ClaudeInVocal.git
   ```

   ```powershell
   cd ClaudeInVocal
   ```

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Déclarer le serveur MCP pour toutes vos conversations, quel que soit le dossier de travail (niveau utilisateur). Remplacez `<dossier>` par le chemin complet du dépôt :

   ```powershell
   claude mcp add --scope user vocal -- "<dossier>\.venv\Scripts\python.exe" "<dossier>\vocal_mcp.py"
   ```

   Sans la commande `claude`, ajoutez à la main dans `%USERPROFILE%\.claude.json`, sous `mcpServers` :

   ```json
   "vocal": {
     "type": "stdio",
     "command": "<dossier>\\.venv\\Scripts\\python.exe",
     "args": ["<dossier>\\vocal_mcp.py"]
   }
   ```

3. Ajouter la consigne suivante dans votre `CLAUDE.md` global (`%USERPROFILE%\.claude\CLAUDE.md`), pour que Claude parle à la fin de chaque réponse :

   ```markdown
   ## Voix (outil vocal)
   À la fin de chaque réponse, appelle l'outil `parler` (serveur MCP « vocal ») avec un résumé oral de ta réponse.
   Donne aussi `sujet` : le sujet de la conversation en quelques mots, à dire après « la conversation sur… » (par exemple « la gestion de la voix », « l'écran de YouTube »). Garde le même sujet tout au long de la conversation, pour que je reconnaisse laquelle parle.
   Le résumé oral :
   - deux à quatre phrases courtes et naturelles, en français, comme si tu parlais à quelqu'un ;
   - l'essentiel seulement (ce qui a été fait, ce qui reste, la question éventuelle), pas une lecture du texte écrit ;
   - aucun code, chemin de fichier, commande, adresse web, tableau, liste ni markdown : dis les noms techniques simplement ou contourne-les.

   Si l'outil `parler` n'est pas disponible (absent de tes outils, ou en erreur), dis-le clairement dès ta première réponse de la conversation, en une phrase au début, par exemple : « L'outil vocal n'est pas disponible dans cette conversation, je réponds seulement par écrit. » Ne le passe pas sous silence. Si `parler` tombe en erreur plus tard dans la conversation, signale-le aussi en une phrase.
   ```

4. Ouvrir une nouvelle conversation Claude Code. Les conversations déjà ouvertes ne voient pas l'outil.

## Utilisation

- **Démarrage :** au premier appel de `parler`, la bulle démarre toute seule, en bas à droite de l'écran. Comptez une quinzaine de secondes pour charger Kokoro, plus le temps du téléchargement la toute première fois.
- **File d'attente :** si plusieurs conversations parlent en même temps, leurs messages passent l'un après l'autre, jamais l'un par-dessus l'autre.
- **Annonce :** quand la voix passe d'une conversation à une autre, elle l'annonce d'abord (« Ici, la conversation sur… »), avec le `sujet` donné par Claude. À défaut, elle utilise le nom du dossier de travail. Le sujet s'affiche aussi dans la barre pendant la lecture.
- **Barre du haut :** elle sert à déplacer la bulle. Elle a trois boutons : ↻ réécoute le dernier message, ■ coupe la voix en cours (la suite de la file continue), ✕ masque la bulle, qui réapparaît au prochain message.
- **Glisser-déposer :** glissez du texte sélectionné (depuis un navigateur, Word, un éditeur…) ou un fichier `.txt` / `.md` sur l'orbe : la barre affiche « Lâchez pour lire », puis le texte est lu tel quel, sans annonce, à la suite de la file. Un long texte met quelques secondes à être préparé.
- **Audios gardés :** un audio n'est supprimé que s'il a été écouté jusqu'au bout, et seulement quand un nouvel audio est généré. Un audio coupé est gardé.

## Réglages

Ils se font par variables d'environnement, dans la section `env` du serveur MCP :

- `VOCAL_VOIX` : la voix Kokoro (par défaut `ff_siwis`, la voix française).
- `VOCAL_VITESSE` : la vitesse de lecture (par défaut `1.1`).
- `VOCAL_PORT` : le port local (par défaut `47321`).

Après un changement, arrêtez la bulle (voir plus bas) : elle redémarre avec les nouvelles valeurs au message suivant.

## Mettre à jour

Depuis le dossier du dépôt, récupérer la dernière version et ses nouvelles dépendances :

```powershell
git pull
```

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Puis arrêter la bulle (voir plus bas) : elle redémarre avec le nouveau code au message suivant.

## Tester à la main

Depuis le dossier du dépôt, démarrer la bulle :

```powershell
.venv\Scripts\pythonw.exe bulle.py
```

Lui faire dire une phrase :

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:47321/parler -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes('{"texte":"Bonjour, je suis prêt.","sujet":"un essai"}'))
```

Arrêter la bulle :

```powershell
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object CommandLine -like '*bulle.py*' | ForEach-Object { Stop-Process -Id $_.ProcessId }
```
