<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="logo/logo-sombre.png"><img src="logo/logo-clair.png" alt="MonitorIP" width="520"></picture></p>

**Télécharger : [dernière version pour Windows et Linux](https://github.com/Erakito/monitorip/releases/latest)**

Inventaire réseau des caméras, enregistreurs, bornes Wi-Fi, interphones, alarmes et switchs, par chantier.
Fonctionne sans Internet. Rien d'autre à installer : tout est inclus.

## Installer
- **Windows 10 / 11 (64 bits)** : double-cliquer sur `MonitorIP-…-Windows-Installation.exe`.
  Le fichier n'est pas signé : si Windows affiche « Windows a protégé votre ordinateur », cliquer sur
  « Informations complémentaires » puis « Exécuter quand même ». Désinstallation depuis les Paramètres Windows.
- **Linux (64 bits, Ubuntu 22.04 / Debian 12 / Fedora 36 ou plus récent)** : rendre `MonitorIP-…-Linux-x86_64.AppImage`
  exécutable (clic droit > Propriétés, ou `chmod +x`), puis double-cliquer. L'application propose de s'ajouter au menu.
- **Mise à jour** : installer la nouvelle version par-dessus. Les chantiers sont conservés.

## Utiliser
1. Créer un chantier, brancher le PC sur le réseau du client, cliquer sur **Scanner**.
2. **Ports PoE d'un enregistreur** : bouton « Lire les ports PoE », puis identifiants de l'enregistreur
   (Hikvision ou Dahua). Ses caméras apparaissent sous lui, avec leur numéro de canal.
3. **Ports PoE d'un switch** : bouton « Ports du switch ». Le switch doit être administrable, avec SNMP v2c activé.
   Lancer un scan juste avant : le switch doit avoir vu passer les adresses MAC.
4. Si un bouton manque, l'appareil n'a pas été reconnu : ouvrir sa **Fiche** et choisir son type.

## À savoir
- Sur un enregistreur, le numéro affiché est celui du **canal**. En plug-and-play il correspond en général au port PoE,
  mais pas si les canaux ont été réaffectés à la main.
- L'état en ligne / hors ligne des caméras d'enregistreur n'est lu que sur Hikvision.
- Un switch PoE non administrable ne peut pas être interrogé : ses caméras sont trouvées, mais pas leur port.
- L'application lit seulement ; elle ne modifie aucun équipement. Les mots de passe ne sont pas enregistrés :
  ne pas les écrire dans les notes, qui sont stockées en clair.
- En HTTP, la communauté SNMP et les échanges avec l'enregistreur circulent en clair sur le réseau
  (le mot de passe de l'enregistreur, lui, n'est jamais envoyé tel quel).
- Données : `chantiers.db`, dans `%LOCALAPPDATA%\MonitorIP` (Windows) ou `~/.local/share/monitorip` (Linux).
  Fermer l'application puis copier ce fichier suffit pour sauvegarder ou passer sur un autre PC.

## Fabriquer les installateurs
`packaging/build.sh` (Docker requis) crée les deux fichiers dans `dist/`. Le numéro de version est dans `packaging/versions.env`.
Sans fabrication : `./lancer.sh` ou `lancer.bat` ouvrent l'application dans le navigateur (Python 3.12+).

## Tests
`python3 tests/test_app.py` et `python3 tests/test_menu.py` (équipements simulés, Linux uniquement)
