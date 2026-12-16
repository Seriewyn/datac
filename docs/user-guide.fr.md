# Guide utilisateur de DATAC

<p align="center"><a href="user-guide.md">English</a> | Français</p>

DATAC enregistre les mesures des voies sélectionnées, affiche les dernières valeurs et les trace à mesure qu’elles arrivent. Pour commencer, consultez les [instructions d’installation](../README.fr.md#installation).

## 1. Connecter un instrument

1. Raccordez l’instrument à l’ordinateur ou au réseau. La **34970A** utilise une liaison RS-232 ou GPIB. Les **34972A** et **DAQ970A** utilisent l’USB ou le réseau local.
2. Ouvrez l’onglet **Instruments** et cliquez sur **Détecter**.
3. Mettez en surbrillance un ou plusieurs instruments dans **Instruments disponibles**, puis appuyez sur **Entrée** ou cliquez sur **Sélectionner**. Leurs voies apparaissent dans **Capteurs**. Utilisez **Maj** pour sélectionner une plage ou **Ctrl** (**Cmd** sur Mac) pour choisir des lignes individuellement. Appuyez sur **Suppr** ou **Retour arrière** pour désélectionner les instruments en surbrillance.

Faites glisser la séparation entre les deux zones pour ajuster leur hauteur.

Pour une liaison RS-232, les paramètres de DATAC doivent correspondre à ceux de la face avant de l’instrument. Après modification, cliquez sur **Vérifier les paramètres**. Si DATAC propose **Utiliser les paramètres détectés**, cette action copie les valeurs détectées dans l’onglet **Instruments**. Les connexions USB et réseau ne demandent aucun réglage série.

## 2. Configurer les voies dans Capteurs

Chaque instrument sélectionné dispose d’une section repliable. Le nom par défaut est son numéro de série ou, à défaut, son adresse VISA. Saisissez un nom unique dans le champ à côté de la flèche pour le modifier.

| Champ | Rôle |
| --- | --- |
| **Balayer** | Inclut la voie dans la prochaine acquisition. |
| **Nom** | Nomme la voie dans le tableau d’acquisition, le graphique et les fichiers enregistrés. |
| **Fonction** et **Gamme** | Définissent la mesure et sa gamme ou le type de capteur. Pour **Thermocouple**, le **type T** est sélectionné par défaut. Choisissez le type de votre sonde dans **Gamme**. |
| **Unité** | Ajoute une unité comme `°C` ou `Pa`. Le libellé seul ne convertit pas la valeur. |
| **Échelle**, **a**, **b**, **c** | Applique **a + b × x + c × x²** à la mesure brute **x**. Pour une conversion linéaire, fixez **c = 0**, utilisez **b** comme gain et **a** comme décalage. |
| **Formule personnalisée** | Cliquez sur **Non définie** pour saisir une fonction qui utilise la mesure brute `x`. L’enregistrement active la mise à l’échelle et affiche l’expression renvoyée. La case **Échelle** contrôle l’application de la formule pendant l’acquisition. Pour retrouver les coefficients polynomiaux, sélectionnez la cellule et appuyez sur Suppr ou Retour arrière, ou choisissez **Ne pas utiliser** dans l’éditeur. |

Appuyez sur **Entrée** dans une cellule modifiable pour l’éditer ou ouvrir sa liste déroulante. Pour une mesure à quatre fils, laissez **Balayer** décoché sur la voie de mesure associée. L’instrument réserve cette voie.

## 3. Enregistrer une acquisition

Dans **Paramètres**, choisissez le **Dossier de destination**, le **Modèle de nom de fichier** et le **Format de fichier**. L’aperçu montre le nom qui sera utilisé. Par exemple, `%A%M%d-%h-%m-%s_data` peut produire `20261202-16-21-32_data.csv`.

Dans **Acquisition et données**, choisissez quand commencer, quand terminer et à quelle fréquence relever une mesure.

| Réglage | Choix |
| --- | --- |
| **Début** | **Immédiatement**, ou **Manuel** avec un délai et son unité. |
| **Fin** | **Jamais**, ou **Manuel** avec une durée et son unité. |
| **Intervalle de balayage** | **Au plus vite**, ou **Manuel** avec un intervalle et son unité. |

Cliquez sur **▶** pour commencer. Le tableau affiche la dernière valeur de chaque voie sélectionnée. Cliquez sur **Pause** pour suspendre l’acquisition, sur **▶** pour la reprendre et sur **■** pour la terminer. Arrêtez l’acquisition avant de modifier les instruments ou les réglages des voies.

Chaque centrale apparaît dans le tableau avant le début du balayage. Les boutons **Lecture/Pause** et **Arrêt** dans la colonne **Ctrl** la pilotent indépendamment. Les commandes du haut démarrent et pilotent une acquisition globale. Pendant une acquisition, seules les commandes utilisées pour la lancer restent disponibles.

Lorsque plusieurs centrales sont sélectionnées, DATAC écrit un fichier par centrale avec sa configuration et ses mesures. Dans **Paramètres**, le modèle de dossier par défaut est `%A%M%d-%h-%m-%s_acquisition` et le modèle de fichier est `%c_data`. Le code `%c` insère le nom de la centrale et DATAC ajoute l’extension du format sélectionné.

DATAC écrit les mesures CSV à mesure qu’elles arrivent, avec un point-virgule entre les champs. Le temps écoulé est exprimé en secondes et le séparateur décimal est le point. L’en-tête des instruments dans les fichiers d’acquisition contient la colonne `Serial number`. Au format XLSX, DATAC écrit les mesures dans un journal CSV temporaire puis crée le classeur à la fin de l’acquisition.

Activez **Paramètres → Horodater chaque capteur** pour écrire une colonne **Date** avant les mesures de chaque capteur dans les nouvelles acquisitions CSV et XLSX. Une colonne **Alarme** peut suivre chaque mesure. Le graphique place chaque point à l’heure de lecture de sa voie.

Lorsque vous cliquez sur **▶**, DATAC peut reprendre la dernière acquisition effectuée si elle contient des fichiers utilisables pour toutes les centrales qui vont balayer et si les réglages correspondent. Sélectionnez **Non** dans la confirmation pour créer de nouveaux fichiers.

Modifier l’horodatage par capteur ou l’inclusion des colonnes d’alarme démarre un nouveau fichier.

### Configurer les alarmes par voie

1. Dans **Paramètres**, cochez **Activer les alarmes**, puis cliquez sur **Appliquer**.
2. Dans **Capteurs**, cochez **Balayer** pour la voie à surveiller. Sous **Alarme**, indiquez un **Minimum**, un **Maximum**, ou les deux. Laissez un champ vide pour désactiver le seuil correspondant.
3. Choisissez une ou plusieurs actions pour cette voie parmi **Bip**, **E-mail** et **Arrêt**. Pour utiliser **E-mail**, configurez et testez d’abord l’adresse dans **Paramètres**.
4. Lancez l’acquisition dans **Acquisition et données**. La colonne **Alarme** indique les dépassements en cours. La dernière alarme reste visible quand la mesure revient dans la plage. L’action **Arrêt** enregistre le balayage qui a déclenché l’alarme avant de terminer l’acquisition.

Saisissez les seuils dans l’unité affichée après la mise à l’échelle, y compris si vous utilisez une formule personnalisée. Si une tension est convertie en pression, par exemple, un **Maximum** de `250` déclenche une alarme au-delà de 250 kPa. Sur le graphique temporel, les points et les segments hors limites apparaissent en rouge avec un contour rouge foncé. L’option **Graphique → Options → Apparence → Afficher les marqueurs d’alarme** contrôle cet affichage.

Pour inclure les états d’alarme dans les CSV et XLSX, cochez **Paramètres → Inclure les alarmes dans les exports**. Une colonne **Alarme** suit chaque colonne de mesure. Le code `0` indique l’absence d’alarme, `1` un dépassement du seuil bas et `2` un dépassement du seuil haut. Les seuils et les actions sont enregistrés avec la configuration des voies. Au chargement d’un fichier contenant des alarmes, DATAC réactive les options utilisées et affiche les états passés.

### Configurer les alertes par e-mail avec Gmail

DATAC envoie les alertes par un serveur SMTP existant. Avec Gmail, il se connecte au serveur de Google par Internet, sans réglage du routeur ni du DNS.

1. Sur le compte Google qui enverra les alertes, activez la **validation en deux étapes** et créez un mot de passe d’application pour DATAC. Si cette option est indisponible sur un compte professionnel ou scolaire, demandez à votre administrateur quel relais SMTP utiliser. [Créer un mot de passe d’application Google](https://support.google.com/accounts/answer/185833?hl=fr)
2. Dans **Paramètres**, activez les alarmes et saisissez le destinataire dans **Adresse e-mail**. Pour un premier essai, vous pouvez utiliser la même adresse Gmail pour l’envoi et la réception.
3. Ouvrez **Options avancées** et saisissez les réglages du tableau. Pour une adresse Gmail, le bouton **Test** peut également renseigner le serveur, le port et l’identifiant automatiquement. [Réglages SMTP de Gmail](https://support.google.com/mail/thread/216010312/how-to-set-up-my-personal-account-to-email-from-an-epson-printer?hl=en)

   | Réglage DATAC | Exemple |
   | --- | --- |
   | **Adresse e-mail** | `votre.nom@gmail.com` ou une autre adresse destinataire |
   | **Serveur SMTP** | `smtp.gmail.com` |
   | **Port SMTP** | `465` (TLS dès l’ouverture de la connexion) |
   | **Adresse d’expédition SMTP** | `votre.nom@gmail.com` |
   | **Identifiant SMTP** | L’adresse Gmail d’envoi complète, par exemple `votre.nom@gmail.com` |
   | **Mot de passe SMTP (session uniquement)** | Le mot de passe d’application créé pour DATAC |

4. Cliquez sur **Test** et vérifiez la boîte de réception, y compris le dossier des courriels indésirables. Quand le message est arrivé, cliquez sur **Appliquer**, puis cochez **E-mail** pour les voies voulues sous **Capteurs → Alarme**.
5. Pour vérifier le déclenchement d’une alarme, lancez une courte acquisition avec un seuil que la mesure devrait franchir. Vérifiez le dépassement dans **Acquisition et données**, puis la réception de l’alerte.

Le mot de passe saisi dans DATAC reste en mémoire jusqu’à la fermeture de l’application. Saisissez-le de nouveau au prochain lancement ou fournissez la variable d’environnement `DATAC_SMTP_PASSWORD` pour un démarrage sans intervention. Par défaut, DATAC espace les envois automatiques d’au moins **30 minutes**, toutes voies confondues, pendant la session. Ce délai se règle sous **Options avancées → Délai minimum entre les e-mails**. Le bouton **Test** permet d’envoyer un message à la demande.

Pour un relais d’établissement, utilisez le serveur, le port, l’expéditeur et les identifiants fournis par votre administrateur. DATAC utilise TLS dès la connexion sur le port 465 et STARTTLS sur les autres ports.

## 4. Tracer et exporter les mesures

Dans **Graphique**, les courbes correspondent aux voies balayées. La colonne **Afficher** permet de masquer ou de rétablir une courbe. Modifiez son apparence avec **Couleur**, **Marqueur** et **Style de trait**. Survolez le graphique pour lire la mesure visible la plus proche. Ouvrez **Options** avec l’engrenage ou faites un clic droit sur le fond du graphique pour accéder aux mêmes réglages. Dans **Grille**, choisissez les lignes X et Y et leur opacité. **Langue → Auto** suit la langue de l’interface.

Sélectionnez plusieurs cellules de la colonne **Marqueur** ou **Style de trait** pour leur appliquer le même choix. Ces colonnes acceptent le copier-coller CSV. Suppr ou Retour arrière rétablit le marqueur rond ou le trait continu.

Dans **Graphique → Options → Axes → Fenêtre temporelle**, choisissez **Manuel** et une durée. L’axe temporel couvre exactement cette durée. Pendant une acquisition, il avance d’une demi-fenêtre quand les mesures atteignent le bord droit. Déplacez la vue ou zoomez pour consulter les mesures précédentes. **Réinitialiser la vue du graphique** rétablit le suivi automatique.

Sur le graphique temporel, DATAC adapte le détail à la vue. La vue d’ensemble conserve les minima et maxima par groupes de points. Zoomez pour retrouver les mesures individuelles. Pendant l’acquisition, les axes en mode automatique s’agrandissent par paliers. DATAC enregistre toutes les mesures.

À l’écran, le graphique utilise l’accélération OpenGL lorsqu’elle est disponible. Sinon, le processeur assure le rendu.

La barre d’outils permet de **Réinitialiser la vue du graphique**, d’**Agrandir le graphique**, de **Zoomer** et d’activer la **Surbrillance des courbes**. Pour zoomer, sélectionnez un rectangle à la souris. Appuyez sur Échap pendant le glisser pour annuler. Si la surbrillance est activée, survolez une courbe ou son entrée de légende pour les faire ressortir. Faites un clic droit sur l’une ou l’autre pour **Isoler cette courbe** ou **Afficher toutes les courbes**. Cette dernière option est aussi disponible via un clic droit sur le graphique.

Dans **Échelle Y du graphe**, le mode **Normalisée** divise chaque courbe par une puissance de dix et **Valeurs brutes** affiche les valeurs mesurées. Le mode **Référence** affiche dix divisions verticales autour d’une ligne centrale fixe. **Référence Y** fixe la valeur au centre de chaque courbe et **Échelle Y** donne sa valeur par division. Faites glisser une courbe verticalement avec l’outil de zoom désactivé pour modifier sa référence. **Réinitialiser la vue du graphique** recalcule la référence et l’échelle de chaque courbe à partir des mesures. Un nom de voie tel que `$$\alpha_2$$` s’affiche en notation mathématique dans le graphique, la légende et les colonnes de nom de voie.

Utilisez **Rapport d’aspect** pour régler le rapport largeur sur hauteur de la zone de tracé, à l’écran et dans les exports d’image et de code Python. **Auto** utilise tout l’espace disponible. Les titres des axes et la légende se trouvent en dehors de cette zone.

Si les points sont nombreux, DATAC affiche un échantillon représentatif qui conserve les extrêmes et les interruptions des courbes. Zoomez pour inspecter les mesures individuelles. Cette optimisation concerne uniquement le rendu à l’écran.

Les dialogues d’export d’image et de code Python s’ouvrent par défaut dans le dossier de l’acquisition.

- **Enregistrer l’image** exporte le graphique en PNG, JPG, PDF ou SVG.
- **Exporter le code** crée un script autonome qui utilise pandas et Matplotlib. Enregistrez d’abord l’acquisition afin que le script puisse trouver ses données. Lancez le script avec Python pour afficher le graphique. Ajoutez `--save` pour choisir un fichier image, ou précisez directement son chemin. Utilisez `--input` pour tracer une autre acquisition DATAC.

```sh
python plot_code.py
python plot_code.py --save plot.pdf
python plot_code.py --input another_acquisition.csv
```

Le script exporté nécessite pandas et Matplotlib. La lecture au format XLSX nécessite aussi openpyxl et les boîtes de dialogue du script utilisent PySide6.

## 5. Enregistrer ou rouvrir une acquisition

- **Fichier → Enregistrer le fichier d’acquisition** sauvegarde la configuration des instruments et des capteurs. Vous pouvez l’utiliser avant de commencer un balayage. Les mesures déjà enregistrées sont incluses si la configuration des voies acquises correspond toujours. DATAC indique quand seule la configuration a été enregistrée.
- **Fichier → Charger un fichier d’acquisition** rouvre un ou plusieurs fichiers DATAC CSV ou XLSX. Sélectionnez plusieurs fichiers à la fois pour restaurer plusieurs centrales. S’il contient des mesures, elles sont restaurées dans **Acquisition et données** et **Graphique**. DATAC vérifie aussi quels instruments du fichier sont disponibles pour une nouvelle acquisition.

## Simuler une acquisition

Lancez DATAC depuis un terminal et ajoutez `--simulate` à la commande de lancement. Utilisez `--simulate 3` pour simuler trois centrales. [Lancer DATAC depuis un terminal](../README.fr.md#lancer-datac-depuis-un-terminal)

Dans **Instruments**, cliquez sur **Détecter** et sélectionnez les centrales 34972A simulées. Dans **Capteurs**, cochez **Balayer** pour les voies à mesurer, puis lancez l’acquisition dans **Acquisition et données**. DATAC affiche et enregistre les mesures simulées avec les paramètres d’acquisition habituels.

## Si un instrument est indisponible

- Vérifiez le câble ou la connexion réseau, puis cliquez de nouveau sur **Détecter**. En USB ou GPIB, consultez les [prérequis de connexion des instruments](../README.fr.md#prérequis-de-connexion-des-instruments).
- En RS-232, vérifiez les réglages en face avant, puis cliquez sur **Vérifier les paramètres** dans **Instruments**.
- Si une configuration chargée contient un instrument que vous n’utiliserez pas, désélectionnez-le ou décochez **Balayer** sur ses voies.
