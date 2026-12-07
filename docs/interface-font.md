# Taille de la police de DATAC

<p align="center"><a href="interface-font.en.md">English</a> | Français</p>

Paramètres → Taille de la police règle la taille de l’interface de 12 à 22 pixels logiques. La valeur par défaut est 15 px. La police du tracé, de ses axes, de ses graduations, de son info-bulle et de sa légende reste indépendante du réglage.

- Dans `src/preferences.py`, la clé `interface/font_size` mémorise la valeur choisie. Dans `src/mainwindow.py`, `MainWindow._apply_interface_font` applique cette valeur au démarrage et après validation des paramètres.
- Dans `src/tabs/sensorstab.py`, les lignes et les colonnes du tableau sont recalculées à partir des dimensions de la nouvelle police.
- Dans `src/tabs/datatab.py`, les boutons Lecture, Pause et Arrêt et leurs icônes grandissent ou rétrécissent avec la police. À 15 px, les boutons mesurent 42 × 36 px et leurs icônes 18 px.
- Dans `src/tabs/graphtab.py`, les colonnes fixes gardent leur largeur de base et s’élargissent si leur titre traduit en a besoin. Ce calcul est refait au changement de langue.
- Dans `src/mainwindow.py`, la barre de menus utilise la police de l’application et le style Qt Fusion sous Windows. Pour retrouver le rendu natif de la barre, retirer le bloc qui commence à `if sys.platform == "win32"` et l’appel `menu_bar.setFont(QApplication.font())` dans `MainWindow.__init__`, ainsi que les imports `sys` et `QStyleFactory` de ce fichier.
- Dans `MainWindow.show_about`, la marge gauche de 16 px décale les noms des contributeurs.

Pour retrouver l’apparence de l’interface avant l’ajout du curseur, sélectionner 15 px et cliquer sur Appliquer.
