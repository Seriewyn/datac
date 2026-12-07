<p align="center">
  <img src="src/resources/logo.svg" alt="Logo de DATAC" width="112">
</p>

<h1 align="center">DATAC</h1>

<p align="center"><a href="README.md">English</a> | Français</p>

DATAC, pour **Data Acquisition**, est une application de bureau qui permet de configurer des instruments de laboratoire, d’enregistrer leurs mesures et de les tracer en temps réel. Elle enregistre les acquisitions aux formats CSV et XLSX et exporte des figures ou des scripts Python autonomes pour reproduire les graphiques.

| Centrale | Connexion | Pilote sous Windows et Linux | Compatibilité macOS dans DATAC |
| --- | --- | --- | --- |
| Agilent / HP 34970A | RS-232 ou GPIB | Pilote série ou pilote GPIB compatible | RS-232 avec un adaptateur compatible, à vérifier. GPIB non validé. |
| Keysight 34972A | USB ou réseau local | Keysight IO Libraries Suite pour la configuration standard | Configuration Keysight indisponible. PyVISA-py via le réseau ou l’USB à vérifier. |
| Keysight DAQ970A | USB ou réseau local | Keysight IO Libraries Suite pour la configuration standard | Configuration Keysight indisponible. PyVISA-py via le réseau ou l’USB à vérifier. |

Pour demander la prise en charge d’un autre instrument, [ouvrez un ticket sur GitHub](https://github.com/Seriewyn/datac/issues/new).

## Captures d’écran

<table>
  <tr>
    <td align="center">
      <a href="docs/imgs/device_setup.png"><img src="docs/imgs/device_setup.png" alt="Onglet Instruments" width="210"></a><br>
      <strong>Instruments</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/sensors.png"><img src="docs/imgs/sensors.png" alt="Onglet Capteurs" width="210"></a><br>
      <strong>Capteurs</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/scan_and_data.png"><img src="docs/imgs/scan_and_data.png" alt="Onglet Acquisition et données" width="210"></a><br>
      <strong>Acquisition et données</strong>
    </td>
    <td align="center">
      <a href="docs/imgs/graph.png"><img src="docs/imgs/graph.png" alt="Onglet Graphique" width="210"></a><br>
      <strong>Graphique</strong>
    </td>
  </tr>
</table>

## Installation

Vous pouvez utiliser une version prête à l’emploi sous Linux ou Windows, installer DATAC dans le menu Démarrer de Windows, ou le lancer depuis les sources sur les trois systèmes.

- [Installer la version précompilée sous Linux](#installer-la-version-précompilée-sous-linux) pour ajouter DATAC au menu des applications sans installer Python.
- [Lancer l’exécutable précompilé sous Windows](#lancer-lexécutable-précompilé-sous-windows) pour utiliser DATAC sans installer Python.
- [Installer DATAC sous Windows](#installer-datac-sous-windows) pour ajouter un raccourci au menu Démarrer et une entrée de désinstallation.
- [Installer et lancer DATAC depuis les sources](#installer-et-lancer-datac-depuis-les-sources) sous Windows, macOS ou Linux.

### Installer la version précompilée sous Linux

Extrayez l’archive autonome adaptée à l’architecture de votre processeur, ouvrez un terminal dans le dossier extrait et lancez la commande suivante.

```sh
sh install.sh
```

Recherchez **DATAC** dans le menu des applications. L’installation s’effectue pour votre compte et ne requiert pas de droits administrateur. Pour mettre DATAC à jour, extrayez la nouvelle version et lancez son script d’installation (voir [les prérequis de connexion des instruments](#prérequis-de-connexion-des-instruments)).

### Lancer l’exécutable précompilé sous Windows

Double-cliquez sur l’exécutable portable `DATAC.exe` dans l’Explorateur de fichiers. Il inclut Python et les dépendances Python de DATAC et peut être lancé depuis le dossier de votre choix (voir [comment compiler l’exécutable portable](#compiler-lexécutable-portable)).

### Installer DATAC sous Windows

Lancez `DATAC-Setup-<version>-windows-x86_64.exe` et suivez les instructions. Ouvrez ensuite **DATAC** depuis le menu Démarrer. Pour le désinstaller, recherchez **DATAC** sous **Paramètres → Applications → Applications installées** (voir [comment créer l’installeur Windows avec Inno Setup](#créer-linstalleur-windows-avec-inno-setup)).

Sous Windows, des pilotes supplémentaires peuvent être nécessaires (voir [les prérequis de connexion des instruments](#prérequis-de-connexion-des-instruments)).

### Installer et lancer DATAC depuis les sources

Installez **Python 3.10 ou une version ultérieure**. Si Git est installé, clonez le dépôt. Si vous avez déjà les sources, ouvrez un terminal dans le dossier qui contient `requirements.txt`.

```sh
git clone https://github.com/Seriewyn/datac.git
cd datac
```

**Windows**

Exécutez ces commandes dans PowerShell depuis la racine du dépôt.

```powershell
py -3 -m venv datac-env
.\datac-env\Scripts\python.exe -m pip install -r requirements.txt
```

**macOS et Linux**

Exécutez ces commandes dans un terminal depuis la racine du dépôt.

```sh
python3 -m venv datac-env
./datac-env/bin/python -m pip install -r requirements.txt
```

#### Lancer DATAC depuis un terminal

À chaque lancement, partez de la racine du dépôt. Utilisez l’interpréteur Python de `datac-env` pour lancer DATAC depuis le dossier `src`.

**Windows (PowerShell)**

```powershell
cd src
..\datac-env\Scripts\python.exe main.py
```

**macOS et Linux**

```sh
. ./datac-env/bin/activate
cd src
python main.py
```

#### Simuler une centrale d’acquisition

Depuis `src`, activez l’environnement Python du projet et exécutez `python main.py --simulate` pour simuler une centrale, ou `python main.py --simulate 3` pour en simuler trois.

Dans **Instruments**, cliquez sur **Détecter** et sélectionnez les centrales 34972A simulées. Dans **Capteurs**, cochez **Balayer** pour les voies à mesurer, puis lancez l’acquisition dans **Acquisition et données**. Le simulateur produit des valeurs variables avec du bruit aléatoire. DATAC les affiche et les enregistre avec les paramètres d’acquisition habituels.

#### Accélération matérielle du graphique

DATAC utilise par défaut le moteur OpenGL de Qt lorsqu’un rendu matériel est disponible. Sinon, le rendu est effectué par le processeur. Les exports d’image et de code Python utilisent leurs propres méthodes de rendu.

#### Ajouter DATAC au menu des applications Linux depuis les sources

Après avoir créé l’environnement Python du projet, exécutez cette commande depuis la racine du dépôt.

```sh
sh install.sh --source
```

Vous obtenez la même entrée **DATAC** dans le menu qu’avec l’installeur de la version précompilée. Si vous déplacez le dépôt, relancez le script depuis son nouvel emplacement.

#### Ajouter DATAC au menu Démarrer depuis les sources sous Windows

Après avoir créé l’environnement Python, appuyez sur **Windows + R**, saisissez `shell:programs`, puis créez dans ce dossier un raccourci nommé **DATAC**. Dans ses propriétés, utilisez les champs suivants en remplaçant `C:\chemin\datac` par le chemin absolu de votre dépôt.

- **Cible** – `"C:\chemin\datac\datac-env\Scripts\pythonw.exe" "C:\chemin\datac\src\main.py"`
- **Démarrer dans** – `C:\chemin\datac\src`

Recherchez **DATAC** dans le menu Démarrer. Pour retirer l’entrée, supprimez le raccourci dans `shell:programs`.

#### Ajouter DATAC aux applications depuis les sources sous macOS

Créez un document **Application** dans Automator, ajoutez l’action **Exécuter un script Shell**, puis collez les commandes suivantes en adaptant le chemin absolu du dépôt (voir [les scripts dans Automator](https://support.apple.com/guide/automator/use-scripts-aut4bb6b2b4f/mac)).

```sh
cd "/Users/votre-nom/datac/src" || exit 1
exec ../datac-env/bin/python main.py
```

Enregistrez le document sous `DATAC.app` dans le dossier `~/Applications`. Ouvrez-le depuis le Finder ou ajoutez-le au Dock. Si vous déplacez le dépôt, mettez à jour le chemin du raccourci Windows ou de l’application Automator.

### Désinstaller DATAC du menu des applications Linux

Exécutez cette commande depuis le dossier de la version extraite ou depuis le dépôt.

```sh
sh uninstall.sh
```

Le script supprime l’entrée du menu, les icônes installées et l’exécutable autonome. Les préférences, les fichiers d’acquisition et les sources sont conservés.

### Prérequis de connexion des instruments

Pour les **34972A** et **DAQ970A**, installez **Keysight IO Libraries Suite** pour utiliser la configuration standard sous Windows ou Linux. Le choix du pilote dépend aussi de l’interface et de la version de votre système.

- **Windows x64** – [Télécharger IO Libraries Suite 2026 Update 1](https://www.keysight.com/ch/de/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637/keysight-io-libraries-suite-2026-update-1.html). Sélectionnez **Download Windows x64 IOLS**.
- **Linux x64** – [Télécharger IO Libraries Suite 2025 pour Linux](https://www.keysight.com/us/content/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637/keysight-io-libraries-suite-2025-for-linux.html). Téléchargez les deux paquets **Prerequisite** et **Main**, puis installez-les dans cet ordre sur une distribution prise en charge.
- **Autres versions et architectures** – [Catalogue des téléchargements Keysight](https://www.keysight.com/zz/en/lib/software-detail/computer-software/io-libraries-suite-downloads-2175637.html).

L’édition Linux fournit un pilote VISA pour Linux. Keysight ne propose pas d’édition macOS et le paquet Linux ne s’installe pas nativement sur macOS. Sur Mac, vous pouvez essayer **PyVISA-py**, inclus dans les dépendances de DATAC, de préférence par réseau local. En USB, installez également libusb. Le fonctionnement avec chaque centrale et interface reste à vérifier sous macOS. **NI-VISA** constitue une autre piste si votre version de macOS et l’interface sont prises en charge (voir [les prérequis de PyVISA-py](https://pyvisa.readthedocs.io/projects/pyvisa-py/en/stable/installation.html) et [la matrice de compatibilité NI-VISA](https://www.ni.com/en/support/documentation/compatibility/17/ni-visa-features-and-operating-system-compatibility.html)).

Pour une liaison RS-232, utilisez un adaptateur série reconnu par votre système. Une liaison GPIB nécessite un pilote compatible avec votre adaptateur GPIB. En USB, votre compte doit pouvoir accéder à l’instrument. En réseau local, vérifiez que le poste et la centrale peuvent communiquer.

Sous Debian ou Ubuntu, installez le paquet `python3-venv` si Python ne parvient pas à créer l’environnement virtuel. Pour accéder à un port RS-232, ajoutez votre compte au groupe `dialout`, puis déconnectez-vous et reconnectez-vous.

```sh
sudo usermod -aG dialout "$USER"
```

## Compilation d’une version autonome

### Linux

Suivez les instructions d’[installation depuis les sources](#installer-et-lancer-datac-depuis-les-sources), puis lancez ces commandes depuis la racine du dépôt. Utilisez un système Linux de même architecture que la cible, avec une version de glibc au plus égale à celle du système le plus ancien que vous souhaitez prendre en charge (voir [Compatibilité de PyInstaller sous Linux](https://pyinstaller.org/en/stable/usage.html#making-gnu-linux-apps-forward-compatible)).

```sh
./datac-env/bin/python -m pip install PyInstaller
./datac-env/bin/python -m PyInstaller --onefile --name datac \
  --collect-submodules pyvisa_py \
  --add-data "src/resources:resources" \
  --add-data "src/acquisition/plot_template.py:acquisition" \
  src/main.py
install -m 644 src/resources/logo.svg dist/datac.svg
install -m 644 src/resources/logo-48.png dist/datac-48.png
install -m 755 install.sh uninstall.sh dist/
```

Après avoir testé l’exécutable, placez-le dans une archive avec ses icônes et les scripts d’installation. Adaptez la version et l’architecture dans le nom de l’archive.

```sh
tar -czf datac-v1.1-linux-x86_64.tar.gz -C dist \
  datac datac.svg datac-48.png install.sh uninstall.sh
```

### Windows

La compilation Windows se fait en deux étapes. **PyInstaller** regroupe DATAC, Python et ses dépendances dans un exécutable portable utilisable directement. Si vous souhaitez distribuer un installeur, **Inno Setup** réutilise cet exécutable, le copie dans le dossier de l’utilisateur, crée un raccourci dans le menu Démarrer et ajoute une entrée de désinstallation. Un lecteur qui souhaite simplement lancer DATAC peut s’arrêter à la première étape (voir [les fonctions d’Inno Setup](https://jrsoftware.org/inno-setup/documentation/topic_whatisinnosetup.htm)).

#### Compiler l’exécutable portable

Suivez les instructions d’[installation depuis les sources](#installer-et-lancer-datac-depuis-les-sources) sur un système Windows équipé de Python x86-64. Vérifiez l’architecture de l’environnement virtuel, puis lancez PyInstaller depuis la racine du dépôt (voir [Options de PyInstaller](https://pyinstaller.org/en/stable/usage.html)).

```powershell
.\datac-env\Scripts\python.exe -c "import platform, struct; assert platform.machine().upper() in ('AMD64', 'X86_64') and struct.calcsize('P') == 8, 'Use x86-64 Python'"
.\datac-env\Scripts\python.exe -m pip install PyInstaller

.\datac-env\Scripts\python.exe -m PyInstaller `
  --onefile --windowed --name DATAC `
  --icon "src/resources/datac.ico" `
  --collect-submodules pyvisa_py `
  --add-data "src/resources:resources" `
  --add-data "src/acquisition/plot_template.py:acquisition" `
  src/main.py
```

PyInstaller crée `dist\DATAC.exe`. Copiez-le en dehors du dépôt et lancez-le pour vérifier qu’il fonctionne de façon autonome. Vérifiez l’icône, connectez un instrument, enregistrez une courte acquisition et exportez un script Python. Pour diagnostiquer un problème de démarrage, compilez avec `--console` à la place de `--windowed` et lancez l’exécutable depuis PowerShell.

#### Créer l’installeur Windows avec Inno Setup

Installez Inno Setup 6.3 ou une version ultérieure et générez d’abord `dist\DATAC.exe` avec PyInstaller. Utilisez ensuite le fichier [DATAC.iss](DATAC.iss) fourni à la racine du dépôt (voir [le téléchargement d’Inno Setup](https://jrsoftware.org/isinfo.php)).

Ouvrez `DATAC.iss` dans le compilateur Inno Setup et choisissez **Build → Compile**. Si le compilateur est dans le `PATH` de PowerShell, vous pouvez également lancer `ISCC.exe .\DATAC.iss` depuis la racine du dépôt. L’exécutable `dist\DATAC-Setup-1.1-windows-x86_64.exe` installe DATAC pour l’utilisateur courant sans droits administrateur (voir [Privilèges d’installation dans Inno Setup](https://jrsoftware.org/inno-setup/documentation/topic_setup_privilegesrequired.htm)).

Testez l’installeur avec un compte Windows standard. Lancez DATAC depuis le menu Démarrer, vérifiez que l’application apparaît sous **Paramètres → Applications → Applications installées**, puis vérifiez que la désinstallation supprime le programme et le raccourci.

## Guide utilisateur

Le [guide utilisateur de DATAC](docs/user-guide.fr.md) présente la configuration des instruments, l’acquisition et l’export des graphiques.

## Contributeurs

- Damien THOMAS
- Elyamine DAHMANA
