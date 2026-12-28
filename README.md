# F-Droid — patch « minuteries de mises à jour & installateur root silencieux »

Dépôt **patcher** (façon Morphe) : il ne contient pas le code de F-Droid, seulement un patch unifié appliqué automatiquement sur **chaque nouvelle version stable officielle** de [F-Droid](https://gitlab.com/fdroid/fdroidclient), puis vérifié, compilé, signé et publié dans les [Releases](../../releases).

## Ce que le patch ajoute

Dans **Paramètres** de l'application :

| Réglage | Choix |
|---|---|
| **Intervalle de recherche des mises à jour** (synchro des dépôts) | heures + minutes, entre 15 min et 999 h 59 |
| **Installation automatique** | Désactivée · Juste après chaque recherche · Minuterie séparée |
| ↳ en mode *Minuterie séparée* | intervalle (h + min, 15 min – 999 h 59) · réseau (Wi-Fi / réseau non facturé ou tout réseau) · seulement en charge · seulement si l'appareil est inactif |
| **Installateur root (silencieux)** | Installe et met à jour via `su` (`/system/bin/pm install`) sans pop-up de confirmation Android (Magisk, KernelSU, APatch) — désactivé par défaut, vérifié avant activation, exclu d'Android Auto Backup |

### Spécificités F-Droid

- Basé sur la variante **full** (partage local Nearby/Swap).
- F-Droid 2.0 sépare déjà la recherche et l'installation, mais avec des durées fixes : **4 h** pour la recherche et **24 h** pour l'installation, cette dernière seulement si l'appareil est inactif. Le patch rend ces durées réglables, ajoute le mode **« Juste après chaque recherche de mises à jour »** (via un travail ponctuel unique `autoAppUpdateImmediate`, aligné sur l'architecture amont) et rend les conditions « en charge » et « appareil inactif » activables (désactivées par défaut).
- Corrige également le chargement à froid des mises à jour lors du réveil de la minuterie et propage proprement l'annulation WorkManager aux tâches en attente.
- **Mode root silencieux** : F-Droid 1.x utilisait `PrivilegedInstaller` via l'extension système `org.fdroid.fdroid.privileged` (supprimée en 2.0 et limitée au certificat officiel de F-Droid). Ce patch ajoute à la place un installateur root direct (`su` + `/system/bin/pm install`, sans dépendance externe) :
  - vérification de l'accès root à l'activation ;
  - préférence stockée dans un fichier local dédié exclu d'Android Auto Backup (consentement propre à l'appareil) ;
  - copie de staging privée avec vérification SHA-256 + manifeste (`packageName` & `versionCode`), garde `UID=0`, tampon début+fin et nettoyage des fichiers orphelins ;
  - notification et état explicite dans les paramètres si le root devient indisponible en arrière-plan (sans bascule silencieuse vers un autre installateur). Accordez un accès root permanent (« Toujours ») pour les mises à jour en arrière-plan ;
  - désinstallation volontairement conservée sur la confirmation Android (`ACTION_DELETE`).
- Textes ajoutés en anglais et en français dans des fichiers dédiés (`strings_timer.xml` et `strings_root.xml`, sans toucher les `strings.xml` amont).

> [!NOTE]
> Android planifie ces tâches de façon **approximative** (WorkManager) : minimum 15 min, et l'exécution peut être retardée par le mode Doze, l'économiseur de batterie ou des conditions non remplies (réseau, charge, inactivité…).

L'application est installée sous un **nom de paquet distinct** (`org.fdroid.fdroid.timer`) : elle cohabite avec la version officielle. Le nom affiché reste « F-Droid ».

> [!IMPORTANT]
> Pour l'**installateur standard** sur Android 12+, une mise à jour automatique n'est silencieuse que si le niveau de SDK ciblé, l'installateur d'origine et la propriété des mises à jour satisfont les exigences d'Android (`PackageInstaller`). Les apps installées par F-Droid officiel peuvent demander une confirmation une première fois. Le **mode root silencieux** (facultatif) contourne ces pop-ups d'installation/mise à jour.

## Fonctionnement automatique (GitHub Actions)

- **Tous les jours à 10h01 (heure de Paris, `timezone: Europe/Paris`)** : le job `check` (lecture seule) vérifie le dernier tag stable officiel `X.Y.Z` de `fdroid/fdroidclient` (les préversions alpha/rc sont ignorées). Rien de nouveau → arrêt en quelques secondes. *(GitHub Actions peut toutefois décaler l'horaire réel en cas de charge.)*
- **Pipeline sécurisé en 3 jobs séparés** :
  1. `check` (`contents: read`) : sélection du tag stable, contrôle anti-régression et détection d'une éventuelle réconciliation de `state.json`.
  2. `build-test` (`contents: read`, sans secrets) : clone du tag officiel → `scripts/apply_patch.sh` (avec récupération du tag de base de `patch-base.json` pour `git apply --3way`) → `ktfmtCheck`, tests unitaires, compilation `androidTest` → build release non signé → vérification de monotonie du `versionCode`.
  3. `sign-and-publish` (`contents: write`, runner isolé) : alignement 16 Ko (`zipalign -P 16`), signature et contrôle strict du certificat + métadonnées `aapt2` (`scripts/sign_apk.sh`) → création d'un brouillon de release + vérification des 2 fichiers (`APK` + `SHA256SUMS.txt`) → publication → mise à jour de `state.json` (récupérable automatiquement si le push échoue).
- Un workflow dédié `validate-patch.yml` valide automatiquement chaque modification de `patches/**` ou `scripts/**` sans signature ni publication.
- **Nommage** : `F-Droid <version officielle> - patch v<version du patch>` (ex. `F-Droid 2.0.3 - patch v0.2.0`).
- **Version du patch** : `+0.1.0` à chaque nouvelle version officielle, `+0.0.1` pour une reconstruction de la même version (ou `minor` pour une nouvelle fonctionnalité majeure).
- **versionCode** = versionCode officiel × 100 + index de reconstruction → toujours croissant (mises à jour acceptées par Android/Obtainium).

### Déclenchement manuel

**Actions → Auto-Patch & Build → Run workflow** :
- `upstream_tag` : vide = dernière stable, ou un tag stable `X.Y.Z` précis ;
- `bump_type` : `auto` / `minor` / `patch` ;
- `force_build` : reconstruire une version déjà publiée (ex. après ajout d'une fonctionnalité ou correction du patch).

## Secrets requis

| Secret | Description |
|---|---|
| `KEY_JKS` | keystore PKCS12 encodé en base64 (une ligne) |
| `ALIAS` | alias de la clé |
| `ANDROID_KEY_PASSWORD` | mot de passe de la clé |
| `ANDROID_STORE_PASSWORD` | mot de passe du keystore |

Empreinte SHA-256 du certificat attendu : `6a06af7388b2dfae619c129b72dde7f005a6b8794384eed716d124a952dfe15a`.

## Mettre à jour le patch

```bash
git clone --depth 1 --branch <tag> https://gitlab.com/fdroid/fdroidclient.git work
bash scripts/apply_patch.sh work      # ou résoudre les conflits à la main
# … modifier / corriger dans work/, ktfmt, compiler, tester …
bash scripts/regen_patch.sh work      # régénère et vérifie patches/fdroid-timer.patch sans toucher votre index Git
```
Puis mettre à jour `patch-base.json`, committer et relancer le workflow avec `force_build`.
