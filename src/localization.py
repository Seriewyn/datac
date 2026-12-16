"""Translations for user-facing DATAC text. Internal configuration values stay unchanged."""

from PySide6.QtCore import QLibraryInfo, QObject, QTranslator

_language = "en"


class GraphTranslator(QTranslator):
    """Translate the pyqtgraph menus and export dialog through Qt."""
    def isEmpty(self):
        """Advertise that this translator resolves strings dynamically."""
        return False

    def translate(self, context, source_text, disambiguation=None, n=-1):
        """Resolve strings for known pyqtgraph contexts and defer the rest to Qt."""
        if context in ("ViewBox", "PlotItem", "GraphicsScene", "Exporter", "Form", "ExportDialog"):
            return GRAPH_FRENCH.get(source_text) or FRENCH.get(source_text)
        return None


def configure_language(app, language):
    """Set the DATAC locale and replace the associated Qt translators."""
    global _language
    _language = language
    if app is None:
        return
    for previous in getattr(app, "_datac_translators", ()):
        app.removeTranslator(previous)
        previous.deleteLater()
    app._datac_translators = []
    if language == "fr":
        translator = QTranslator(app)
        directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load("qtbase_fr", directory):
            app.installTranslator(translator)
            app._datac_translators.append(translator)
        graph_translator = GraphTranslator(app)
        app.installTranslator(graph_translator)
        app._datac_translators.append(graph_translator)


TIME_UNITS = (("s", 1), ("min", 60), ("h", 3600), ("d", 86400))


def tr(text, *, language=None, **values):
    """Translate a source string and substitute named placeholders."""
    if (language or _language) == "fr":
        text = FRENCH.get(text, text)
    return text.format(**values) if values else text


def current_language():
    """Return the active interface language code."""
    return _language


def bind_text(widget, source, setter="setText", **values):
    """Set a Qt text property and retain its source for live retranslation."""
    bindings = getattr(widget, "_datac_text_bindings", None)
    if bindings is None:
        bindings = widget._datac_text_bindings = {}
    bindings[setter] = (source, values)
    getattr(widget, setter)(tr(source, **values))
    return widget


def bind_choices(combo, choices):
    """Populate a combo box with translated labels and stable item data."""
    combo._datac_choices = tuple(choices)
    for source, value in combo._datac_choices:
        combo.addItem(tr(source), value)


def retranslate_widgets(root):
    """Refresh the bound labels and combo items in an existing QObject tree."""
    for widget in (root, *root.findChildren(QObject)):
        for setter, (source, values) in getattr(widget, "_datac_text_bindings", {}).items():
            getattr(widget, setter)(tr(source, **values))
        for index, (source, _) in enumerate(getattr(widget, "_datac_choices", ())):
            widget.setItemText(index, tr(source))


FRENCH = {
    "d": "j",
    "General": "Général",
    "Average visible curves": "Calculer la moyenne des courbes visibles",
    "Continue acquisition?": "Continuer l’acquisition ?",
    "Continue in loaded files": "Continuer dans les fichiers chargés",
    "All loaded instruments": "Toutes les centrales chargées",
    "The loaded files can only be continued if every selected file still exists "
    "and its sensor settings match.": "La reprise exige que chaque fichier sélectionné existe toujours "
    "et que les réglages de ses capteurs correspondent.",
    "The sensor settings have not changed. Continue recording in {path}?": "Les paramètres des capteurs sont identiques. Continuer l’enregistrement dans {path} ?",
    "Choose No to start a new acquisition file.": "Choisis Non pour démarrer un nouveau fichier d’acquisition.",
    "The acquisition file is already in use.": "Le fichier d’acquisition est déjà utilisé.",
    "The acquisition file changed while it was being read.": "Le fichier d’acquisition a changé pendant sa lecture.",
    "The acquisition file changed since it was opened. Reload it before continuing.": "Le fichier d’acquisition a changé depuis son ouverture. Recharge-le avant de continuer.",
    "Custom formula": "Formule personnalisée",
    "Undefined": "Non définie",
    "Save": "Enregistrer",
    "Reset": "Réinitialiser",
    "Don't use": "Ne pas utiliser",
    "Use x for the raw reading. Available functions: abs, sqrt, exp, log, log10, sin, cos, tan.": "Utilisez x pour la mesure brute. Fonctions disponibles : abs, sqrt, exp, log, log10, sin, cos, tan.",
    "The formula is too long.": "La formule est trop longue.",
    "Enter a valid scaling function.": "Saisissez une fonction de correction valide.",
    "Use def scaling(x): with optional assignments followed by one return.": "Utilisez def scaling(x): avec des affectations facultatives suivies d’un seul return.",
    "Use finite numeric constants.": "Utilisez des constantes numériques finies.",
    "Use only numbers, defined variables and supported math operations.": "Utilisez uniquement des nombres, des variables définies et des opérations mathématiques prises en charge.",
    "Cannot assign to {name}.": "Impossible d’affecter une valeur à {name}.",
    "The formula returned a non-finite value.": "La formule a renvoyé une valeur non finie.",
    "Invalid custom formula on channel {channel}: {error}": "Formule personnalisée invalide sur la voie {channel} : {error}",
    "File": "Fichier",
    "About": "À propos",
    "&Save configuration": "&Enregistrer la configuration",
    "&Load Configuration": "&Charger la configuration",
    "Settings": "Paramètres",
    "Language": "Langue",
    "Appearance": "Apparence",
    "Font size": "Taille de la police",
    "Auto": "Auto",
    "Light": "Clair",
    "Dark": "Sombre",
    "Preview": "Aperçu",
    "Acquisition files": "Fichiers d’acquisition",
    "Output folder": "Dossier de destination",
    "Choose folder…": "Choisir un dossier…",
    "Choose an acquisition folder": "Choisir un dossier pour les acquisitions",
    "Filename template": "Modèle de nom de fichier",
    "Timestamp each sensor": "Horodater chaque capteur",
    "Invalid per-channel timestamp columns.": "Colonnes d’horodatage par voie invalides.",
    "The recording options do not match the columns in the existing file.": "Les options d’enregistrement ne correspondent pas aux colonnes du fichier existant.",
    "Per-channel timestamps are missing from the readings.": "Les horodatages par voie manquent dans les mesures.",
    "The instrument returned invalid reading timestamps.": "La centrale a renvoyé des horodatages de mesure invalides.",
    "File format": "Format de fichier",
    "Preview: {filename}": "Aperçu : {filename}",
    "Naming codes: %d day, %M month, %A four-digit year, %a two-digit year, %h hour, %m minute, %s second, %% percent sign.": "Codes de nommage : %d jour, %M mois, %A année sur quatre chiffres, %a année sur deux chiffres, %h heure, %m minute, %s seconde, %% signe pour cent.",
    "On Windows, colons in filenames become hyphens.": "Sous Windows, les deux-points dans les noms de fichier sont remplacés par des tirets.",
    "Select or enter an output folder.": "Sélectionnez ou saisissez un dossier de destination.",
    "Enter a filename without a directory.": "Saisissez un nom de fichier sans chemin de dossier.",
    "Use a valid filename.": "Saisissez un nom de fichier valide.",
    "Unknown naming code: {code}": "Code de nommage inconnu : {code}",
    "Clipboard CSV separator (one character)": "Séparateur CSV du presse-papiers (un caractère)",
    "Invalid separator": "Séparateur incorrect",
    "Enter one CSV separator character.": "Saisissez un seul caractère valide comme séparateur CSV.",
    "About DATAC": "À propos de DATAC",
    "Contributors": "Contributeurs",
    "Device Setup": "Instruments",
    "Sensors": "Capteurs",
    "Scan and Data": "Acquisition et données",
    "Detach tab": "Détacher l’onglet",
    "Graph": "Graphique",
    "Acquisition running": "Acquisition en cours",
    "An acquisition is running. Stop it and close Datac?": "Une acquisition est en cours. L’arrêter et fermer DATAC ?",
    "No device selected": "Aucun instrument sélectionné",
    "Select at least one instrument.": "Sélectionnez au moins un instrument.",
    "Save configuration": "Enregistrer la configuration",
    "Save acquisition file": "Enregistrer le fichier d’acquisition",
    "Load acquisition file": "Charger un fichier d’acquisition",
    "Acquisition files (*.csv *.xlsx)": "Fichiers d’acquisition (*.csv *.xlsx)",
    "Excel Files (*.xlsx)": "Fichiers Excel (*.xlsx)",
    "Acquisition file saved to:\n{filename}": "Fichier d’acquisition enregistré dans :\n{filename}",
    "Choose a different file while the acquisition is recording.": "Choisissez un autre fichier pendant l’enregistrement de l’acquisition.",
    "Wait for the acquisition to stop before loading a file.": "Attendez l’arrêt de l’acquisition avant de charger un fichier.",
    "The acquisition columns do not match the configured channels.": "Les colonnes d’acquisition ne correspondent pas aux voies configurées.",
    "Invalid acquisition data row {row}.": "Ligne de mesures incorrecte : {row}.",
    "Reading XLSX files requires openpyxl.": "La lecture des fichiers XLSX nécessite openpyxl.",
    "Could not read the XLSX acquisition: {error}": "Impossible de lire l’acquisition XLSX : {error}",
    "Export code": "Exporter le code",
    "Expand graph": "Agrandir le graphique",
    "Restore graph layout": "Rétablir la disposition du graphique",
    "Save the acquisition file before exporting the Python code.": "Enregistrez le fichier d’acquisition avant d’exporter le code Python.",
    "Python files (*.py)": "Fichiers Python (*.py)",
    "CSV Files (*.csv)": "Fichiers CSV (*.csv)",
    "Save failed": "Échec de l’enregistrement",
    "Saved": "Enregistré",
    "The previous measurements belong to a different configuration.": (
        "Les mesures précédentes correspondent à une autre configuration."
    ),
    "Configuration saved to:\n{filename}": "Configuration enregistrée dans :\n{filename}",
    "Detection running": "Détection en cours",
    "Wait for detection to finish before loading.": "Attendez la fin de la détection avant de charger une configuration.",
    "Load Configuration": "Charger la configuration",
    "Load failed": "Échec du chargement",
    "Acquisition stopping": "Acquisition en cours d’arrêt",
    "Wait for the acquisition to stop before detecting instruments.": "Attendez l’arrêt de l’acquisition avant de détecter les instruments.",
    "Wait for the acquisition to stop before checking settings.": "Attendez l’arrêt de l’acquisition avant de vérifier les paramètres.",
    "Instrument found at another address": "Instrument trouvé à une autre adresse",
    "Use {model} at {port} in place of {previous}?": "Utiliser {model} à l’adresse {port} à la place de {previous} ?",
    "RS-232 settings differ": "Les paramètres RS-232 diffèrent",
    "Reconnect the instruments and click Detect in Device Setup.": "Reconnectez les instruments et cliquez sur Détecter dans l’onglet Instruments.",
    "Unavailable instruments:": "Instruments indisponibles :",
    "Instrument verification": "Vérification des instruments",
    "Check RS-232 settings": "Vérifier les paramètres RS-232",
    "Detected → saved:": "Détecté → enregistré :",
    "Detected → selected:": "Détecté → sélectionné :",
    "Set the values on the right on the instrument's front panel, then click Check settings in Device Setup.": "Réglez les valeurs de droite en façade, puis cliquez sur Vérifier les paramètres dans l’onglet Instruments.",
    "{instrument} answered with different settings.": "{instrument} a répondu avec des paramètres différents.",
    "To use the selected settings, set the values on the right on the instrument's front panel, then retry.": "Pour utiliser les paramètres sélectionnés, réglez les valeurs de droite en façade puis réessayez.",
    "Could not verify the configured instrument at {port}.": "Impossible de vérifier l’instrument configuré à l’adresse {port}.",
    "Selected settings: {settings}": "Paramètres sélectionnés : {settings}",
    "Check the connection and match the selected settings on the front panel.": "Vérifiez la connexion et réglez les paramètres sélectionnés en façade.",
    "Not selected": "Non sélectionné",
    "Selected (config ready)": "Sélectionné (configuration prête)",
    "IDN: (unknown)": "IDN : (inconnu)",
    "Match these settings to the instrument's front panel.": "Faites correspondre ces paramètres à ceux de la façade de l’instrument.",
    "Check settings": "Vérifier les paramètres",
    "Instrument unavailable. Reconnect it and click Detect.": "Instrument indisponible. Reconnectez-le et cliquez sur Détecter.",
    "Configure and connect to instruments": "Configurer les instruments et s’y connecter",
    "Detect": "Détecter",
    "Available devices": "Instruments disponibles",
    "Select": "Sélectionner",
    "Deselect": "Désélectionner",
    "Configuration of selected devices": "Configuration des instruments sélectionnés",
    "No devices detected.": "Aucun instrument détecté.",
    "Device not recognized (no driver/UI schema). Cannot be selected.": "Instrument non reconnu (pilote ou configuration indisponible). Sélection impossible.",
    " (unrecognized)": " (non reconnu)",
    "USB/LAN connection. No serial settings required.": "Connexion USB/LAN. Aucun réglage série nécessaire.",
    "Scanning is unavailable for {model} on {port}.": "Le balayage n’est pas disponible pour {model} sur {port}.",
    "Channel {channel} does not match the installed module ({module}).": (
        "La voie {channel} ne correspond pas au module installé ({module})."
    ),
    "Pt100 (α = 0.00385)": "Pt100 (α = 0,00385)",
    "Pt1000 (α = 0.00385)": "Pt1000 (α = 0,00385)",
    "Thermistor (4-wire)": "Thermistance 4 fils",
    "Capacitance": "Capacité",
    "Diode": "Diode",
    "DAC sense": "Mesure de retour du CNA",
    "Fixed": "Fixe",
    "1 V DC": "1 V CC",
    "Unsupported instrument model {model}.": "Modèle d’instrument non pris en charge : {model}.",
    "Invalid {setting} for {port}.": "Paramètre {setting} incorrect pour {port}.",
    "Detection is already running.": "Une détection est déjà en cours.",
    "Detection error": "Erreur de détection",
    "Device not recognized": "Instrument non reconnu",
    "This device is not recognized (no class/UI schema).\nSelection is not possible.": "Cet instrument n’est pas reconnu (pilote ou configuration indisponible).\nSélection impossible.",
    "Baudrate": "Débit en bauds",
    "Data Bits": "Bits de données",
    "Data bits": "Bits de données",
    "Parity": "Parité",
    "Stop bits": "Bits d’arrêt",
    "Flow control": "Contrôle de flux",
    "None": "Aucun",
    "Even": "Paire",
    "Odd": "Impaire",
    "Instrument": "Instrument",
    "Instrument name": "Nom de l’instrument",
    "Channel number": "Numéro de voie",
    "Channel name": "Nom de voie",
    "Number": "Numéro",
    "Name": "Nom",
    "Channel": "Voie",
    "Scan": "Balayer",
    "Function": "Fonction",
    "Range": "Gamme",
    "Unit": "Unité",
    "Scale": "Échelle",
    "Normalize": "Normaliser",
    "Graph Y scale": "Échelle Y du graphe",
    "Normalized": "Normalisée",
    "Raw values": "Valeurs brutes",
    "Reference": "Référence",
    "Ref": "Réf",
    "Scale Y": "Échelle Y",
    "Reference Y": "Référence Y",
    "Positive measurement units per division": "Valeur positive d’une division dans l’unité de mesure",
    "Measurement at the center line": "Valeur de mesure sur la ligne centrale",
    "Measurement": "Mesure",
    "Scaling (a+bx+cx²)": "Correction (a+bx+cx²)",
    "Unit text": "Unité",
    "Value": "Valeur",
    "Alarm": "Alarme",
    "Enable alarms": "Activer les alarmes",
    "Beep": "Bip",
    "Email": "E-mail",
    "Stop": "Arrêt",
    "Include alarms in exports": "Inclure les alarmes dans les exports",
    "Email address": "Adresse e-mail",
    "Test": "Test",
    "Advanced options": "Options avancées",
    "SMTP server": "Serveur SMTP",
    "SMTP port": "Port SMTP",
    "SMTP sender": "Adresse d’expédition SMTP",
    "SMTP username": "Identifiant SMTP",
    "Minimum time between emails": "Délai minimum entre les e-mails",
    "Enter a valid email address first.": "Renseignez d’abord une adresse e-mail valide.",
    "Enter the sending account’s SMTP or app password in Advanced options.":
        "Saisissez le mot de passe SMTP ou d’application du compte d’envoi dans les options avancées.",
    "SMTP password (session only)": "Mot de passe SMTP (session uniquement)",
    "Kept in memory until Datac closes.": "Conservé en mémoire jusqu’à la fermeture de Datac.",
    "Set an email address in Settings to use email alarms.": "Renseignez une adresse e-mail dans les paramètres pour activer cette action.",
    "An automatic test email was sent.": "Un e-mail de test automatique vous a été envoyé.",
    "Email could not be sent. Check the SMTP settings.": "L’e-mail n’a pas pu être envoyé. Vérifiez les paramètres SMTP.",
    "Datac alarm test": "Test d’alarme Datac",
    "Datac alarm": "Alarme Datac",
    "This is an automatic test email from Datac.": "Cet e-mail de test a été envoyé automatiquement par Datac.",
    "Show alarm markers": "Afficher les marqueurs d’alarme",
    "Invalid alarm actions.": "Actions d’alarme invalides.",
    "Invalid alarm status columns.": "Colonnes d’état d’alarme invalides.",
    "Below minimum": "Sous le minimum",
    "Above maximum": "Au-dessus du maximum",
    "Invalid alarm threshold on channel {channel}.": "Seuil d’alarme invalide sur la voie {channel}.",
    "Alarm minimum exceeds maximum on channel {channel}.": "Le minimum d’alarme dépasse le maximum sur la voie {channel}.",
    'Invalid alarm threshold "{value}".': 'Seuil d’alarme invalide « {value} ».',
    "Last alarm at {time} · {instrument} / {channel} · {status} ({reading})":
        "Dernière alarme à {time} · {instrument} / {channel} · {status} ({reading})",
    "Minimum": "Minimum",
    "Maximum": "Maximum",
    "DC Volts": "Tension continue",
    "AC Volts": "Tension alternative",
    "DC Current": "Courant continu",
    "AC Current": "Courant alternatif",
    "Frequency": "Fréquence",
    "Resistance": "Résistance 2 fils",
    "Resistance (4-wire)": "Résistance 4 fils",
    "Period": "Période",
    "Thermocouple": "Thermocouple",
    "RTD (2-wire)": "RTD 2 fils",
    "RTD (4-wire)": "RTD 4 fils",
    "Thermistor": "Thermistance",
    "α = 0.00385": "α = 0,00385",
    "α = 0.00391": "α = 0,00391",
    "2.252 kΩ": "2,252 kΩ",
    "Read": "Lecture",
    "Read and reset": "Lecture et remise à zéro",
    "Channel {sense} is used by 4-wire channel {source}. Uncheck Scan for channel {sense}.": (
        "La voie {sense} est utilisée par la voie {source} en 4 fils. "
        "Décochez Scan pour la voie {sense}."
    ),
    "Temperature": "Température",
    "The MKT 50 response was incomplete.": "La réponse du MKT 50 est incomplète.",
    "The serial port did not return an MKT 50 status response.": "Le port série n’a pas renvoyé d’état du MKT 50.",
    "The MKT 50 status response has no serial number.": "La réponse d’état du MKT 50 ne contient pas de numéro de série.",
    "The MKT 50 only supports temperature on channels 1 and 2.": "Le MKT 50 mesure uniquement la température sur les voies 1 et 2.",
    "The MKT 50 returned an invalid temperature field.": "Le MKT 50 a renvoyé un champ de température invalide.",
    "The MKT 50 did not return measurements. Check that it is in measuring mode.": "Le MKT 50 n’a renvoyé aucune mesure. Vérifiez qu’il est en mode mesure.",
    "The MKT 50 returned duplicate temperature fields.": "Le MKT 50 a renvoyé des champs de température en double.",
    "The MKT 50 driver only supports reading measurements.": "Le pilote du MKT 50 prend uniquement en charge la lecture des mesures.",
    "Digital Input": "Entrée numérique",
    "Totalizer": "Totalisateur",
    "Stop the acquisition in Scan and Data before editing sensors.": "Arrêtez l’acquisition dans Acquisition et données avant de modifier les capteurs.",
    "Cannot paste CSV": "Impossible de coller le CSV",
    "The CSV selection does not fit in the table.": "La sélection CSV dépasse les limites du tableau.",
    "Invalid {column} value \"{value}\" on channel {channel}.": "Valeur \"{value}\" incorrecte pour {column} sur la voie {channel}.",
    "Invalid numeric coefficient \"{value}\".": "Coefficient numérique incorrect : \"{value}\".",
    "Expand or collapse instrument channels": "Déplier ou replier les voies de l’instrument",
    "Could not read the instrument's channels.": "Impossible de lire les voies de l’instrument.",
    "Could not read modules in slots {slots}.": "Impossible de lire les modules aux emplacements {slots}.",
    "No scannable channels detected.": "Aucune voie à balayer n’a été détectée.",
    "Select instruments in Device Setup to configure their channels.": "Sélectionnez des instruments dans l’onglet Instruments pour configurer leurs voies.",
    "The instrument returned an incomplete identification response.": "L’instrument a renvoyé une identification incomplète.",
    "Different instrument responded ({model}, {serial}).": "Un autre instrument a répondu ({model}, {serial}).",
    "Check that the RS-232 settings in Device Setup match the instrument.": "Vérifiez que les paramètres RS-232 dans l’onglet Instruments correspondent à ceux de la centrale.",
    "Could not verify the instruments for the checked channels:": "Impossible de vérifier les instruments des voies cochées :",
    "Reconnect them and click Detect in Device Setup, or uncheck their channels in Sensors.": "Reconnectez-les et cliquez sur Détecter dans Instruments, ou décochez leurs voies dans Capteurs.",
    "Could not configure {port}: {error}": "Impossible de configurer {port} : {error}",
    "Start": "Début",
    "End": "Fin",
    "Immediately": "Immédiatement",
    "Manual": "Manuel",
    "Time window": "Fenêtre temporelle",
    "From the beginning": "Depuis le début",
    "Time window duration": "Durée de la fenêtre temporelle",
    "Time window unit": "Unité de la fenêtre temporelle",
    "Never": "Jamais",
    "Fastest": "Au plus vite",
    "Scan interval": "Intervalle de balayage",
    "Start acquisition": "Lancer l’acquisition",
    "No channels selected": "Aucune voie sélectionnée",
    "In the Sensors tab, check Scan for at least one channel before starting an acquisition.": (
        "Dans l’onglet Capteurs, cochez la case « Balayer » pour au moins une voie avant de lancer l’acquisition."
    ),
    "Stop acquisition": "Arrêter l’acquisition",
    "Pause acquisition": "Mettre l’acquisition en pause",
    "Resume acquisition": "Reprendre l’acquisition",
    "Reconnect an instrument and click Detect in Device Setup": "Reconnectez un instrument et cliquez sur Détecter dans l’onglet Instruments",
    "Acquisition will start once the current scan stops": "L’acquisition démarrera après l’arrêt du balayage en cours",
    "Start once the current scan stops": "Démarrer après l’arrêt du balayage en cours",
    "{field} value": "Valeur — {field}",
    "{field} unit": "Unité — {field}",
    "{instrument} did not respond with the saved settings.": "{instrument} n’a pas répondu avec les paramètres enregistrés.",
    "Saved: {value}": "Enregistré : {value}",
    "Detected: {value}": "Détecté : {value}",
    "Use the detected settings and update Device Setup, or change the settings on the instrument's front panel and retry with the saved settings.": "Utilisez les paramètres détectés pour mettre à jour l’onglet Instruments, ou modifiez les paramètres en façade et réessayez avec les valeurs enregistrées.",
    "Use detected settings": "Utiliser les paramètres détectés",
    "Retry saved settings": "Réessayer les paramètres enregistrés",
    "Acquisition failed": "Échec de l’acquisition",
    "The acquisition filename points to a directory.": "Le nom du fichier d’acquisition désigne un dossier.",
    "XLSX recording": "Enregistrement XLSX",
    "To keep recording efficient, DATAC writes each measurement to a temporary CSV file. It generates the XLSX workbook when the acquisition ends.": (
        "Pour limiter le temps d’écriture pendant l’acquisition, DATAC enregistre chaque mesure dans "
        "un fichier CSV temporaire. Le classeur XLSX est généré à la fin de l’acquisition."
    ),
    "XLSX recording requires openpyxl. Install it or select CSV in Settings.": "L’enregistrement XLSX nécessite openpyxl. Installez-le ou choisissez CSV dans Paramètres.",
    "Could not save acquisition file {path}: {error}": "Impossible d’enregistrer le fichier d’acquisition {path} : {error}",
    "Recovery journal: {path}": "Journal de récupération : {path}",
    "Time ({unit})": "Temps ({unit})",
    "Normalized value": "Valeur normalisée",
    "Frequency ({unit})": "Fréquence ({unit})",
    "FFT amplitude": "Amplitude FFT",
    "Normalized FFT amplitude": "Amplitude FFT normalisée",
    "Derivative dY/dt": "Dérivée dY/dt",
    "Normalized derivative dY/dt": "Dérivée normalisée dY/dt",
    "Y value": "Valeur Y",
    "Normalized Y value": "Valeur Y normalisée",
    "{label} − mean": "{label} − moyenne",
    "Grid": "Grille",
    "Background": "Fond",
    "Time unit": "Unité de temps",
    "Aspect ratio": "Rapport d’aspect",
    "Save image": "Enregistrer l’image",
    "Save graph": "Enregistrer le graphique",
    "Show": "Afficher",
    "Color": "Couleur",
    "Marker": "Marqueur",
    "Linestyle": "Style de trait",
    "PNG image (*.png)": "Image PNG (*.png)",
    "JPEG image (*.jpg *.jpeg)": "Image JPEG (*.jpg *.jpeg)",
    "PDF document (*.pdf)": "Document PDF (*.pdf)",
    "SVG image (*.svg)": "Image SVG (*.svg)",
    "Replace existing image?": "Remplacer l’image existante ?",
    "Replace existing file?": "Remplacer le fichier existant ?",
    "The file already exists:\n{path}\n\nReplace it?": "Le fichier existe déjà :\n{path}\n\nLe remplacer ?",
    "Graph export failed": "Échec de l’export du graphique",
    "Could not encode the graph image.": "Impossible d’encoder l’image du graphique.",
    "Could not render the graph.": "Impossible de produire le rendu du graphique.",
    "Normalized value = measured value ÷ this factor": "Valeur normalisée = valeur mesurée ÷ ce facteur",
    "Show {label}": "Afficher {label}",
    "Color for {label}": "Couleur de {label}",
    "Choose curve color": "Choisir la couleur de la courbe",
    "Marker for {label}": "Marqueur de {label}",
    "Linestyle for {label}": "Style de trait de {label}",
    "Solid": "Continu",
    "Dashed": "Tireté",
    "Dotted": "Pointillé",
    "Dash-dot": "Mixte",
    "Circle": "Cercle",
    "Square": "Carré",
    "Triangle": "Triangle",
    "Diamond": "Losange",
    "Cross": "Croix",
    "Plus": "Plus",
    "Star": "Étoile",
    "Choose hue and saturation": "Choisir la teinte et la saturation",
    "Recent colors": "Couleurs récentes",
    "Brightness": "Luminosité",
    "Apply": "Appliquer",
    "Entire Scene": "Figure entière",
    "ViewBox": "Zone de tracé",
    "Plot": "Graphique",
    "Reset plot view": "Réinitialiser la vue du graphique",
    "Reset view": "Réinitialiser la vue",
    "Zoom": "Zoom",
    "Curve highlighting": "Surbrillance des courbes",
    "Enable curve highlighting": "Activer la surbrillance des courbes",
    "Disable curve highlighting": "Désactiver la surbrillance des courbes",
    "Isolate curve": "Isoler cette courbe",
    "Show all curves": "Afficher toutes les courbes",
    "Average visible curves point by point.": "Calcule la moyenne point par point des courbes visibles.",
    "Blue": "Bleu",
    "Orange": "Orange",
    "Green": "Vert",
    "Red": "Rouge",
    "Purple": "Pourpre",
    "Brown": "Brun",
    "Pink": "Rose",
    "Gray": "Gris",
    "Olive": "Olive",
    "Cyan": "Cyan",
    "White": "Blanc",
    "Pearl gray": "Gris perle",
    "Silver": "Argent",
    "Slate gray": "Gris ardoise",
    "Charcoal": "Gris charbon",
    "Black": "Noir",
    "Ice blue": "Bleu glacier",
    "Sky blue": "Bleu ciel",
    "Cornflower blue": "Bleu bleuet",
    "Royal blue": "Bleu royal",
    "Deep blue": "Bleu profond",
    "Navy": "Bleu marine",
    "Turquoise": "Turquoise",
    "Teal": "Sarcelle",
    "Mint": "Vert menthe",
    "Lime": "Vert citron",
    "Forest green": "Vert forêt",
    "Pine green": "Vert sapin",
    "Lemon yellow": "Jaune citron",
    "Gold": "Or",
    "Peach": "Pêche",
    "Coral": "Corail",
    "Burgundy": "Bordeaux",
    "Magenta": "Magenta",
    "Lavender": "Lavande",
    "Violet": "Violet",
    "Invalid channel or function for channel {channel}.": "Voie ou fonction incorrecte pour la voie {channel}.",
    "Invalid range for channel {channel}.": "Gamme incorrecte pour la voie {channel}.",
    "Channel {channel} requires numeric coefficients with a decimal point.": "Les coefficients de la voie {channel} doivent être numériques, avec un point décimal.",
    "The sensor settings have not changed for the files below. Continue recording in them?": "Les paramètres des capteurs sont identiques pour les fichiers ci-dessous. Voulez-vous y reprendre l’acquisition ?",
    "Choose No to start new acquisition files.": "Choisissez Non pour créer de nouveaux fichiers d’acquisition.",
    "Folder template for multiple instruments": "Modèle de dossier pour plusieurs centrales",
    "Filename template for multiple instruments": "Modèle de fichier pour plusieurs centrales",
    "Use %c for the instrument name in filenames for multiple instruments.": "Utilisez %c pour insérer le nom de la centrale dans les noms de fichier.",
    "Instrument name already used: {name}. Choose unique instrument names.": "Le nom « {name} » est déjà utilisé. Choisissez un nom différent pour chaque centrale.",
    "The selected files contain the same instrument address more than once.": "Les fichiers sélectionnés contiennent plusieurs fois la même adresse d’instrument.",
    "Acquisition files saved to:\n{folder}": "Fichiers d’acquisition enregistrés dans :\n{folder}",
    "Expected a Datac configuration file.": "Un fichier de configuration DATAC est attendu.",
    "An acquisition file must contain one instrument.": "Un fichier d’acquisition doit contenir une seule centrale.",
    "Invalid device header.": "En-tête des instruments incorrect.",
    "Invalid device row at line {line}.": "Instrument incorrect à la ligne {line}.",
    "Missing or duplicate device at line {line}.": "Instrument manquant ou en double à la ligne {line}.",
    "The configuration contains no instruments.": "La configuration ne contient aucun instrument.",
    "Invalid channel header.": "En-tête des voies incorrect.",
    "Invalid channel row at line {line}.": "Voie incorrecte à la ligne {line}.",
    "Invalid or duplicate channel at line {line}.": "Voie incorrecte ou en double à la ligne {line}.",
    "Scan list and trigger settings": "Liste de balayage et paramètres de déclenchement",
    "Channel {number} ({function}, {measurement_range})": "Voie {number} ({function}, {measurement_range})",
    "Expected {count} configured channels, instrument reports {actual}.": "{count} voies configurées attendues, l’instrument en signale {actual}.",
    "Expected {count} readings, received {actual}.": "{count} mesures attendues, {actual} reçues.",
    "{model} did not complete the scan within 30 seconds.": "Le {model} n’a pas terminé le balayage dans les 30 secondes.",
    "Scanning is unavailable for {model}.": "Le balayage n’est pas disponible pour {model}.",
    "Serial port access denied: {ports}": "Accès refusé aux ports série : {ports}",
    "{baud} baud, {bits} data bits, {parity}, {stop} stop bit(s), {flow}": "{baud} bauds, {bits} bits de données, parité {parity}, {stop} bit(s) d’arrêt, {flow}",
}


GRAPH_FRENCH = {
    "ViewBox options": "Options d’affichage",
    "View All": "Tout afficher",
    "axis": "axe",
    "Mouse Mode": "Mode de la souris",
    "3 button": "3 boutons",
    "1 button": "1 bouton",
    "Plot Options": "Options du tracé",
    "Transforms": "Transformations",
    "Downsample": "Sous-échantillonnage",
    "Average": "Moyenne",
    "Alpha": "Opacité",
    "Points": "Points",
    "Export...": "Exporter…",
    "Export": "Exporter",
    "Item to export:": "Élément à exporter :",
    "Export format": "Format d’export",
    "Export options": "Options d’export",
    "Close": "Fermer",
    "Copy": "Copier",
    "Link Axis:": "Lier l’axe :",
    "Invert Axis": "Inverser l’axe",
    "Mouse Enabled": "Activer la souris",
    "Visible Data Only": "Données visibles seulement",
    "Auto Pan Only": "Déplacement automatique uniquement",
    "Clip to View": "Limiter à la zone visible",
    "Max Traces:": "Nombre maximal de courbes :",
    "Peak": "Pics",
    "Forget hidden traces": "Retirer les courbes masquées de la mémoire",
    "Mean": "Moyenne",
    "Subsample": "Prendre un point sur N",
    "Log X": "X logarithmique",
    "Log Y": "Y logarithmique",
    "Y vs. Y'": "Y′ en fonction de Y",
    "Power Spectrum (FFT)": "Amplitude du spectre (FFT)",
    "Subtract Mean": "Soustraire la moyenne",
    "Show X Grid": "Afficher la grille X",
    "Show Y Grid": "Afficher la grille Y",
    "Opacity": "Opacité",
    "separator": "Séparateur",
    "precision": "Précision",
    "columnMode": "Disposition des colonnes",
    "width": "Largeur",
    "height": "Hauteur",
    "antialias": "Anticrénelage",
    "background": "Fond",
    "invertValue": "Inverser les valeurs",
    "scaling stroke": "Mise à l’échelle des traits",
    "Print Document": "Imprimer le document",
    "Scalable Vector Graphics": "Image vectorielle SVG",
    "Image File": "Fichier image",
    "Image File (PNG, TIF, JPG, ...)": "Fichier image (PNG, TIF, JPG…)",
    "Scalable Vector Graphics (SVG)": "Image vectorielle (SVG)",
    "CSV of original plot data": "CSV des données d’origine",
    "HDF5 Export: plot (x,y)": "Export HDF5 des données (x, y)",
    "Matplotlib Window": "Fenêtre Matplotlib",
    "Printer": "Imprimante",
    "<html><head/><body><p>Links this axis with another view. When linked, both views will display the same data range.</p></body></html>":
        "Lie cet axe à une autre vue pour afficher les mêmes limites.",
    "<html><head/><body><p>Percent of data to be visible when auto-scaling. It may be useful to decrease this value for data with spiky noise.</p></body></html>":
        "Pourcentage des données visibles en échelle automatique. Diminuez-le pour atténuer l’effet des pics de bruit.",
    "<html><head/><body><p>Automatically resize this axis whenever the displayed data is changed.</p></body></html>":
        "Ajuste automatiquement l’axe quand les données affichées changent.",
    "<html><head/><body><p>Set the range for this axis manually. This disables automatic scaling. </p></body></html>":
        "Définit manuellement les limites de l’axe et désactive l’ajustement automatique.",
    "<html><head/><body><p>Minimum value to display for this axis.</p></body></html>":
        "Valeur minimale affichée sur l’axe.",
    "<html><head/><body><p>Maximum value to display for this axis.</p></body></html>":
        "Valeur maximale affichée sur l’axe.",
    "<html><head/><body><p>Inverts the display of this axis. (+y points downward instead of upward)</p></body></html>":
        "Inverse le sens de l’axe.",
    "<html><head/><body><p>Enables mouse interaction (panning, scaling) for this axis.</p></body></html>":
        "Active le déplacement et le zoom à la souris sur cet axe.",
    "<html><head/><body><p>When checked, the axis will only auto-scale to data that is visible along the orthogonal axis.</p></body></html>":
        "Ajuste les limites à partir des données visibles le long de l’autre axe.",
    "<html><head/><body><p>When checked, the axis will automatically pan to center on the current data, but the scale along this axis will not change.</p></body></html>":
        "Centre l’affichage sur les données sans modifier l’échelle de l’axe.",
    "Display averages of the curves displayed in this plot. The parameter list allows you to choose parameters to average over (if any are available).":
        "Affiche la moyenne des courbes. La liste permet de choisir les paramètres à moyenner lorsqu’ils sont disponibles.",
    "Plot only the portion of each curve that is visible. This assumes X values are uniformly spaced.":
        "Trace uniquement la partie visible de chaque courbe. Les valeurs de X doivent être régulièrement espacées.",
    "If multiple curves are displayed in this plot, check this box to limit the number of traces that are displayed.":
        "Limite le nombre de courbes affichées.",
    "Downsample by drawing a saw wave that follows the min and max of the original data. This method produces the best visual representation of the data but is slower.":
        "Sous-échantillonne en conservant les minima et maxima. Cette méthode préserve mieux les détails et prend plus de temps.",
    'If multiple curves are displayed in this plot, check "Max Traces" and set this value to limit the number of traces that are displayed.':
        "Cochez Nombre maximal de courbes, puis saisissez le nombre de courbes à afficher.",
    "If MaxTraces is checked, remove curves from memory after they are hidden (saves memory, but traces can not be un-hidden).":
        "Libère la mémoire des courbes masquées, qui ne pourront plus être réaffichées.",
    "Downsample by taking the mean of N samples.":
        "Sous-échantillonne en calculant la moyenne de N points.",
    "Downsample by taking the first of N samples. This method is fastest and least accurate.":
        "Conserve le premier de N points. Cette méthode est rapide et moins précise.",
    "Automatically downsample data based on the visible range. This assumes X values are uniformly spaced.":
        "Adapte le sous-échantillonnage à la zone visible. Les valeurs de X doivent être régulièrement espacées.",
    "Downsample data before plotting. (plot every Nth sample)":
        "Sous-échantillonne avant le tracé en prenant un point sur N.",
}
