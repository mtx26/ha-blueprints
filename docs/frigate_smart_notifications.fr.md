# Frigate Smart Notifications (BP2)

[English](frigate_smart_notifications.en.md) · [Tests](frigate_smart_notifications-tests.md)

Blueprint Home Assistant qui notifie les revues Frigate sur les téléphones
(application Companion) selon des règles répétables. Il fonctionne avec toute
caméra Frigate, seul ou avec le blueprint de filtrage IA des faux positifs
(BP1). Il ne valide aucune classe, n'écrit aucune étiquette dans Frigate et
n'appelle jamais de fournisseur IA.

[![Importer le blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_smart_notifications.yaml)

## Prérequis

- Home Assistant 2026.12 ou plus récent, MQTT configuré sur le broker de
  Frigate, intégration Frigate (caméras enregistrées dans HA).
- Application Companion sur chaque téléphone destinataire.
- Deux paquets YAML, une seule fois (un blueprint ne peut créer ni commande
  REST, ni capteur, ni script) :
  - [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml),
    l'accès à l'API de Frigate partagé avec le blueprint de filtrage (BP1),
    dont BP2 utilise `frigate_api_review` ;
  - [`examples/packages/frigate_smart_notifications.yaml`](../examples/packages/frigate_smart_notifications.yaml) :
    deux lectures de plus (`frigate_api_review_id`, `frigate_api_events`),
    l'état des notifications conservé au redémarrage
    (`sensor.frigate_smart_notifications`) et une minuterie qui réveille
    l'automatisation sans bloquer sa file
    (`script.frigate_smart_notifications_timer`), le script d'envoi
    (`script.frigate_smart_notifications_send`) et l'exclusion de
    l'historique.

  Les copier dans `<config>/packages/`, activer les paquets dans
  `configuration.yaml`, remplacer `http://frigate.example:5000` par l'adresse
  interne de Frigate (port 5000, jamais exposé à Internet), puis redémarrer :

  ```yaml
  homeassistant:
    packages: !include_dir_named packages
  ```

  Les lectures envoient `X-Cache-Bypass: 1` : sans cet en-tête, le nginx de
  Frigate 0.18.4 renvoie des réponses JSON vieilles de 5 s au plus (marque ou
  description périmée).

Le paquet exclut aussi de l'historique le capteur d'état et ses événements
(`recorder: exclude:`, fusionné avec votre configuration) : l'état dépasse la
taille que l'historique accepte, et il est conservé par le capteur lui-même.

## Configuration

Une automatisation vise une instance Frigate. Elle contient autant de règles
que nécessaire ; chaque règle active est évaluée.

### Réglages généraux (champs 1 à 7)

| N° | Champ (clé YAML) | Défaut |
|---|---|---|
| 1 | Instance Frigate (`frigate_instance`) | obligatoire |
| 2 | Exclure les faux positifs (`exclude_false_positives`) | non |
| 3 | Actualisation silencieuse (`silent_updates`) | oui |
| 4 | Délai maximal avant notification (`max_wait`, avancé) | 8 s |
| 5 | Si le blueprint de filtrage ne répond pas (`no_confirmation`, avancé) | autoriser les objets non marqués |
| 6 | Délai minimal entre actualisations (`min_update_interval`, avancé) | 2 s |
| 7 | Préfixe MQTT (`mqtt_prefix`, avancé) | `frigate` |

Réglages hors des 37 champs, imposés par les limites de HA :
`bp1_automation` (automatisation BP1 facultative : tant qu'elle n'est pas
`on`, l'exclusion est suspendue), `api_connection` (préfixe des commandes
REST de l'instance, `frigate_api`, comme dans BP1), `false_positive_label`
(marque de BP1, `false_positive`) et `review_url` (page des revues de la
caméra, pour le bouton Vidéo).

### Règles (champs 8 à 37)

| N° | Clé | Défaut |
|---|---|---|
| 8 | `name` | obligatoire |
| 9 | `enabled` | oui |
| 10 | `cameras` | vide = toutes les caméras de l'instance |
| 11 | `severities` | `[alert]` |
| 12 | `objects` | vide = tous |
| 13 | `priority_fields` | `[delivery]` |
| 14 | `presence` | `always` ; `any_present`, `none_present`, `all_present`, `any_absent` |
| 15 | `presence_zone` | `zone.home` |
| 16 | `people` | vide = toutes les entités `person` |
| 17 | `days` | les sept jours |
| 18-19 | `start_time`, `end_time` | 00:00 et 00:00 (journée complète) |
| 20 | `cooldown` | 10 min |
| 21 | `shared_cooldown` | oui |
| 22 | `cooldown_per_object` | non |
| 23 | `wait_for_ai` | oui |
| 24-26 | `priority_ignores_hours`, `_presence`, `_cooldown` | oui |
| 27 | `renotify_on_priority` | oui |
| 28 | `devices` | obligatoire |
| 29 | `critical` | `never` ; `priority`, `always` |
| 30-31 | `show_image`, `show_description` | oui |
| 32 | `tap_action` | `review` ; `live`, `none` |
| 33-34 | `video_button`, `live_button` | oui |
| 35-37 | `title`, `message`, `sound` | automatiques |

Le titre et le message acceptent `{camera}`, `{objects}`, `{description}` et
`{level}` : une valeur d'une règle répétable n'est pas un modèle Jinja.

Exemples : [`examples/frigate_smart_notifications/`](../examples/frigate_smart_notifications/).

## Comportement

**Messages lus** : `{préfixe}/reviews` (revues), `{préfixe}/tracked_object_update`
(descriptions IA) et, si l'exclusion est active,
`{préfixe}/blueprints/objects/evaluated` (confirmations de BP1). Ils peuvent
arriver dans n'importe quel ordre. Chaque message relit les objets de la
revue dans l'API (`/api/event_ids`), une fois pour toutes les règles. La revue
elle-même n'est lue (`/api/review/...`) que si l'automatisation ne la connaît
pas encore. Une revue qu'aucune règle ne concerne n'est pas conservée ; une
revue inconnue terminée depuis plus d'une minute n'est jamais notifiée.
Au-delà de 30 revues gardées, les revues jamais notifiées partent d'abord.

**Attente** : au premier traitement d'une revue qu'une règle concerne, une
seule échéance (8 s) est fixée. La règle attend la description de ses objets
(si `wait_for_ai`) et la confirmation de BP1 (si l'exclusion est active) ;
elle notifie dès que tout est là, au plus tard à l'échéance. Une mise à jour ne
repousse pas l'échéance. Sans description, l'alerte reste classique, sans
priorité inventée.

**Objets** : avec l'exclusion, un objet portant la marque est écarté ; sans
confirmation à l'échéance, le champ 5 s'applique. Une réponse API incomplète
n'est jamais un rejet. En mode autonome, les marques sont ignorées.

**Priorité** : un champ de `priority_fields` égal au booléen JSON `true` dans
la description d'un objet admissible. Une chaîne `"true"`, un nombre ou un
champ absent ne donnent aucune priorité. Un objet marqué ne priorise rien.

**Texte affiché** : la phrase `description` du JSON, ou une phrase libre.
Jamais de JSON brut : un JSON invalide ou entre balises garde le texte de
l'alerte classique (les objets).

**Filtres** : horaires, présence, délai entre notifications ; une priorité
les ignore selon les champs 24 à 26. Le son critique ne contourne aucun
filtre.

**Par téléphone** : le niveau le plus élevé parmi les règles autorisées ; le
contenu de la première règle autorisée à ce niveau, dans l'ordre du
formulaire ; le son critique si une règle autorisée le demande. Une
notification par instance, revue et téléphone (même `tag`). Chaque envoi part
dans un script à part (`script.frigate_smart_notifications_send`), après
l'enregistrement de l'état : un téléphone sans action de notification (sans
push, désactivé) échoue seul, dans le journal, sans faire resonner les autres.

| Transition | Résultat |
|---|---|
| Aucun envoi → règle autorisée | Premier envoi, même tardif |
| Normale → prioritaire | Une seule nouvelle sonnerie par revue (champ 27) |
| Prioritaire → normale | Jamais de son ; actualisation silencieuse si activée |
| Contenu modifié | Actualisation silencieuse (champs 3 et 6) ; doublons ignorés |
| Tous les objets pertinents marqués | Retrait (exclusion active, aucune autre règle ne la garde) |
| Marque retirée ensuite | Nouvel examen, nouvel envoi |

**Clic et boutons** : le clic ouvre l'aperçu de la revue exacte, servi par
l'intégration Frigate de HA. Le bouton Vidéo n'existe que si `review_url` est
renseigné. Avec Advanced Camera Card, sans modifier la carte :

```text
/lovelace/<tableau>?advanced-camera-card-action.camera_select={camera}&advanced-camera-card-action.review
```

Cette page ouvre la **dernière revue de la caméra**, qui n'est pas forcément
celle de la notification si une activité a suivi. Les caméras de la carte
doivent avoir `id: <nom Frigate>` (`{camera}` est le nom de la caméra dans
Frigate). C'est un chemin relatif : il s'ouvre dans l'application, avec sa
session. Sinon, aucun bouton Vidéo : HA ne sert la vidéo d'une revue
(`/api/frigate/<client_id>/vod/...`) qu'à un utilisateur connecté, et le clip
d'un objet n'est jamais proposé à la place. Le bouton Direct ouvre la caméra
(`entity_id:camera.x`). Le `tag` est court et stable
(`frigate-<8 derniers caractères de l'instance>-<revue>`, 64 octets au plus,
limite d'iOS ; au-delà, `frigate-` suivi d'une empreinte md5). Les envois passent
par une file unique (`script.frigate_smart_notifications_send`, `mode: queued`) :
ils partent dans l'ordre, mais un relais push lent retarde les suivants,
jusqu'à 10 s par envoi (délai de `mobile_app`).

## Choix par défaut

| Question | Défaut retenu | Autres options |
|---|---|---|
| Départ du délai entre notifications | Premier envoi effectif de la règle pour une revue ; ni les mises à jour ni les détections suivantes ne le prolongent ; une revue retirée (tout marqué) ne compte pas | Dernière détection (comportement de l'intégration Netvue) |
| Deux règles au même niveau | Contenu de la première règle de la liste du formulaire ; son critique si une règle autorisée le demande | Fusionner les contenus |
| Seconde hausse de priorité | Une seule sonnerie prioritaire par revue et téléphone ; ensuite actualisation silencieuse. Champ 27 désactivé : aucune seconde sonnerie | Sonner à chaque hausse |
| Jours et minuit | Le jour coché est celui du début de la plage (22 h-7 h le vendredi couvre samedi 3 h) | Jour civil courant |
| Présence inconnue | Une personne indisponible n'est pas dans la zone : avec « toutes présentes », elle bloque l'envoi | La compter présente |
| API coupée avec l'exclusion | Sans réponse ni confirmation à l'échéance, le champ 5 décide : `allow_unmarked` (défaut) envoie l'alerte d'un objet dont la marque est inconnue | `suspend` : rien n'est envoyé sans confirmation ni réponse (strict) |
| Revue encore absente (404) | Attendre le message de la revue, qui la fait connaître | Relire l'API à part |

## Limites

- Le préfixe MQTT, l'API et la marque de BP1 ne se déduisent pas de
  l'instance : un déclencheur MQTT n'accepte qu'un modèle limité et un
  blueprint ne lit ni la configuration de Frigate ni celle d'un autre
  blueprint. HA ne permet pas de détecter le périmètre ni la marque de
  BP1 : l'exclusion se choisit à la main ; seul l'état `on`/`off` de
  l'automatisation BP1 choisie est lu.
- Le formulaire répétable de HA permet d'ajouter, modifier, réordonner et
  supprimer une règle, pas de la dupliquer (copie en YAML). Une nouvelle règle
  reçoit tous les défauts ; une règle écrite en YAML sans une clé l'affiche
  vide alors que le blueprint applique le défaut. HA accepte une règle sans
  téléphone (`devices: []`) : elle n'envoie rien (statut `no phone`).
- Une caméra dont l'entité est indisponible n'est pas notifiée (jamais
  d'élargissement de la sélection).
- Deux automatisations qui visent le même téléphone et la même revue
  partagent la notification (même `tag`) mais sonnent chacune.
- Aucune reprise après un redémarrage de HA (v1) : une attente ou une mise à
  jour différée en cours est abandonnée. L'état conservé évite seulement de
  sonner deux fois ; le message suivant de la revue (mise à jour, fin) la
  traite à nouveau.
- Android et iOS réels non testés : remplacement, retrait, son critique,
  ouverture de l'aperçu, de la page `review_url` et `entity_id:` sont à vérifier sur les appareils.
- Android, à vérifier : après un balayage de la notification, une
  actualisation silencieuse (`alert_once`) recrée une notification qui peut
  sonner. Hypothèse non testée ; désactiver le champ 3 l'évite.
