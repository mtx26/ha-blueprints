# Frigate – Smart notifications (BP2)

[English](frigate_smart_notifications.en.md) · [Tests](frigate_smart_notifications-tests.md)

Blueprint Home Assistant qui notifie les revues Frigate sur les téléphones
(application Companion) selon des règles répétables. Il fonctionne avec toute
caméra Frigate, seul ou avec le blueprint de filtrage IA des faux positifs
([BP1, « Frigate – AI false alarm filter »](bp1.fr.md)). Il ne valide aucune classe,
n'écrit aucune étiquette dans Frigate et n'appelle jamais de fournisseur IA.
Suivi : [#25](https://github.com/mtx26/netvue-bridge/issues/25).

[![Importer le blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_smart_notifications.yaml)

## Prérequis

- Home Assistant 2026.12 ou plus récent, MQTT configuré sur le broker de
  Frigate, intégration Frigate (caméras enregistrées dans HA).
- Application Companion sur chaque téléphone destinataire.
- Relais de notifications de l'intégration Frigate activé (option
  « Enable the unauthenticated notification event proxy », active par
  défaut) : l'image et l'aperçu de revue des notifications passent par lui.
- Pour les descriptions et les priorités : l'IA générative de Frigate,
  réglée pour répondre selon la [réponse JSON attendue](bp1.fr.md#réponse-json-attendue).
  Sans IA, voir **Attente** plus bas.
- Un paquet YAML, une seule fois (un blueprint ne peut créer ni commande
  REST, ni capteur, ni script) :
  [`examples/packages/frigate_smart_notifications.yaml`](../examples/packages/frigate_smart_notifications.yaml) :
  deux lectures de l'API de Frigate (`frigate_api_review_id`, pour une revue
  que l'automatisation ne garde plus à la fin de sa minuterie, et
  `frigate_api_events`), l'état des notifications conservé au redémarrage
  (`sensor.frigate_smart_notifications`) et une minuterie qui réveille
  l'automatisation sans bloquer sa file
  (`script.frigate_smart_notifications_timer`), le script d'envoi
  (`script.frigate_smart_notifications_send`) et l'exclusion de
  l'historique. Le paquet de BP1 (`frigate_api.yaml`) n'est pas nécessaire.

  Le copier dans `<config>/packages/`, activer les paquets dans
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

Seconde instance Frigate : ajouter [`examples/frigate_smart_notifications/second_instance_package.yaml`](../examples/frigate_smart_notifications/second_instance_package.yaml),
puis créer une automatisation par instance (préfixe de connexion et préfixe
MQTT de l'instance).

## Configuration

Une automatisation vise une instance Frigate. Elle contient autant de règles
que nécessaire ; chaque règle active est évaluée.

Le formulaire est en anglais. Les tableaux donnent ses libellés, dans
l'ordre et sans leur précision entre parenthèses, et la clé YAML de chaque
champ ; le guide désigne les champs par leur clé.

Seules les sections « Frigate » et « Notification rules » sont ouvertes :
choisir l'instance et ajouter une règle (nom, téléphones) suffit. Les deux
autres sections sont repliées ; leurs valeurs par défaut conviennent à une
instance Frigate laissée telle qu'installée, sans BP1. Les sections ne
changent pas les clés : une automatisation existante reste valide sans
modification. Pourquoi le préfixe MQTT et le nom des `rest_command` restent
nécessaires : [Pourquoi pas un seul champ Frigate ?](bp1.fr.md#pourquoi-pas-un-seul-champ-frigate-)

### Sections

| Section | Libellé du formulaire | Clé | Défaut |
|---|---|---|---|
| Frigate | Frigate instance | `frigate_instance` | obligatoire |
| Notification rules | Rules | `rules` | voir ci-dessous |
| False alarm filter (optional), repliée | Skip false alarms | `exclude_false_positives` | non |
| False alarm filter | False alarm filter automation (optional) | `bp1_automation` | vide ; si renseignée, l'exclusion est suspendue tant qu'elle n'est pas `on` |
| False alarm filter | If the filter does not answer in time | `no_confirmation` | `allow_unmarked` (notifier les objets non marqués) ; `suspend` |
| False alarm filter | Sub label of a false alarm | `false_positive_label` | `false_positive`, la marque de BP1 |
| Advanced, repliée | Reviews page | `review_url` | vide : le toucher ouvre l'aperçu de la revue |
| Advanced | Update notifications quietly | `silent_updates` | oui |
| Advanced | Longest wait before notifying (seconds) | `max_wait` | 8 s |
| Advanced | Shortest time between two updates (seconds) | `min_update_interval` | 2 s |
| Advanced | MQTT topic prefix | `mqtt_prefix` | `frigate` |
| Advanced | REST commands name | `api_connection` | `frigate_api`, comme dans BP1 |

### Règles (section Notification rules)

| Libellé du formulaire | Clé | Défaut |
|---|---|---|
| Name | `name` | obligatoire |
| Enabled | `enabled` | oui |
| Phones (Companion app) | `devices` | obligatoire |
| Cameras | `cameras` | vide = toutes les caméras de l'instance |
| Notify for | `severities` | `[alert]` (Alerts) ; `detection` (Detections) |
| Objects | `objects` | vide = tous |
| Days | `days` | les sept jours |
| From, Until | `start_time`, `end_time` | 00:00 et 00:00 (journée complète) |
| Only when | `presence` | `always` ; `any_present`, `none_present`, `all_present`, `any_absent` |
| Zone | `presence_zone` | `zone.home` |
| People | `people` | vide = toutes les entités `person` |
| Cooldown between notifications (minutes) | `cooldown` | 10 min |
| One cooldown for all the rule's cameras | `shared_cooldown` | oui |
| Separate cooldown per object type | `cooldown_per_object` | non |
| Wait for the AI description | `wait_for_ai` | oui ; à désactiver sans IA |
| Priority when the AI answers true for | `priority_fields` | `[delivery]` |
| Priority skips the days and hours, the presence check, the cooldown | `priority_ignores_hours`, `_presence`, `_cooldown` | oui |
| Ring again once when the priority rises | `renotify_on_priority` | oui |
| Critical notification | `critical` | `never` ; `priority`, `always` |
| Show an image, Show the AI description | `show_image`, `show_description` | oui |
| Touching the notification opens | `tap_action` | `review` ; `live`, `none` |
| Video button, Live button | `video_button`, `live_button` | oui |
| Title, Message, Sound | `title`, `message`, `sound` | automatiques |

Le titre et le message acceptent `{camera}`, `{objects}`, `{description}` et
`{level}` : une valeur d'une règle répétable n'est pas un modèle Jinja.

Exemples : [`examples/frigate_smart_notifications/`](../examples/frigate_smart_notifications/).

## Comportement

**Messages lus** : `{préfixe}/reviews` (revues), `{préfixe}/tracked_object_update`
(descriptions IA) et, si l'exclusion est active,
`{préfixe}/blueprints/objects/evaluated` (confirmations de BP1). Ils peuvent
arriver dans n'importe quel ordre. Chaque message relit les objets de la
revue dans l'API (`/api/event_ids`, 50 objets au plus par revue), une fois
pour toutes les règles. Seuls les messages de revue disent quelle revue
contient un objet : Frigate n'enregistre ce lien qu'en les publiant, son API
ne le connaît pas plus tôt. Une description ou une confirmation dont l'objet
n'est encore dans aucune revue gardée attend le message de la revue qui le
liste (la confirmation est gardée, la description est lue à ce moment). Une
revue qu'aucune règle ne concerne n'est pas conservée ; une
revue inconnue terminée depuis plus d'une minute n'est jamais notifiée.
Au-delà de 30 revues gardées, les revues jamais notifiées partent d'abord.

**Attente** : au premier traitement d'une revue qu'une règle concerne, une
seule échéance (8 s) est fixée. La règle attend la description de ses objets
(si `wait_for_ai`) et la confirmation de BP1 (si l'exclusion est active) ;
elle notifie dès que tout est là, au plus tard à l'échéance. Une mise à jour ne
repousse pas l'échéance. Sans description, l'alerte reste classique, sans
priorité inventée. Sans IA générative dans Frigate, désactiver `wait_for_ai`
dans chaque règle ; sinon chaque notification attend `max_wait` (8 s).

**Objets** : avec l'exclusion, un objet portant la marque est écarté ; sans
confirmation à l'échéance, `no_confirmation` s'applique. Une réponse API incomplète
n'est jamais un rejet. En mode autonome, les marques sont ignorées.

**Priorité** : un champ de `priority_fields` égal au booléen JSON `true` dans
la description d'un objet admissible. Une chaîne `"true"`, un nombre ou un
champ absent ne donnent aucune priorité. Avec l'exclusion, un objet marqué ne
priorise rien.

**Texte affiché** : la phrase `description` du JSON, ou une phrase libre.
Jamais de JSON brut : un JSON invalide ou entre balises garde le texte de
l'alerte classique (les objets).

**Filtres** : horaires, présence, délai entre notifications ; une priorité
les ignore selon `priority_ignores_hours`, `_presence` et `_cooldown`. Le son critique ne contourne aucun
filtre.

**Par téléphone** : le niveau le plus élevé parmi les règles autorisées ; le
contenu de la première règle autorisée à ce niveau, dans l'ordre du
formulaire ; le son critique si une règle autorisée le demande. Une
notification par instance, revue et téléphone (même `tag`). Les envois partent
après l'enregistrement de l'état, par le script d'envoi décrit plus bas.

| Transition | Résultat |
|---|---|
| Aucun envoi → règle autorisée | Premier envoi, même tardif |
| Normale → prioritaire | Une seule nouvelle sonnerie par revue et par téléphone (`renotify_on_priority`) |
| Prioritaire → normale | Jamais de son ; actualisation silencieuse si activée |
| Contenu modifié | Actualisation silencieuse (`silent_updates`, `min_update_interval`) ; doublons ignorés |
| Tous les objets pertinents marqués | Retrait (exclusion active, aucune autre règle ne la garde) |
| Marque retirée ensuite | Nouvel examen, nouvel envoi |

**Toucher et boutons** : toucher la notification ouvre la page `review_url`
dans l'application quand elle est renseignée ; sinon, l'aperçu animé de la
revue exacte, servi par l'intégration Frigate de HA, que l'application passe
au navigateur (Safari sur iPhone, essai réel du 15/12). Les boutons
s'appellent « Live » et « Video », en anglais sur le téléphone. Le bouton
« Video » n'existe que si `review_url` est renseigné et que le toucher ouvre
autre chose (`tap_action` à `live` ou `none`) ; ce champ accepte `{camera}`, `{review_id}` et `{client_id}`.
Avec Advanced Camera Card, sans modifier la carte :

```text
/lovelace/<tableau>?advanced-camera-card-action.camera_select={camera}&advanced-camera-card-action.review
```

Cette page ouvre la **dernière revue de la caméra**, qui n'est pas forcément
celle de la notification si une activité a suivi. Les caméras de la carte
doivent avoir `id: <nom Frigate>` (`{camera}` est le nom de la caméra dans
Frigate). C'est un chemin relatif : il s'ouvre dans l'application, avec sa
session. Sinon, aucun bouton « Video » : HA ne sert la vidéo d'une revue
(`/api/frigate/<client_id>/vod/...`) qu'à un utilisateur connecté, et le clip
d'un objet n'est jamais proposé à la place. Le bouton « Live » ouvre la caméra
(`entity_id:camera.x`). Le `tag` est court et stable
(`frigate-<8 derniers caractères de l'instance>-<revue>`, 64 octets au plus,
limite d'iOS ; au-delà, `frigate-` suivi d'une empreinte md5).

**Script d'envoi** : chaque envoi part dans le script
`script.frigate_smart_notifications_send` (`mode: queued`), après
l'enregistrement de l'état. Un téléphone sans action de notification (sans
push, désactivé) échoue seul, dans le journal, sans faire sonner à nouveau les
autres téléphones. Les envois partent dans l'ordre, mais un relais push lent
retarde les suivants, jusqu'à 10 s par envoi (délai de `mobile_app` dans
Home Assistant 2026.12.2).

## Choix par défaut

| Question | Défaut retenu | Autres options |
|---|---|---|
| Départ du délai entre notifications | Premier envoi effectif de la règle pour une revue ; ni les mises à jour ni les détections suivantes ne le prolongent ; une revue retirée (tout marqué) ne compte pas | Dernière détection |
| Deux règles au même niveau | Contenu de la première règle de la liste du formulaire ; son critique si une règle autorisée le demande | Fusionner les contenus |
| Seconde hausse de priorité | Une seule sonnerie prioritaire par revue et téléphone ; ensuite actualisation silencieuse. `renotify_on_priority` désactivé : aucune seconde sonnerie | Sonner à chaque hausse |
| Jours et minuit | Le jour coché est celui du début de la plage (22 h-7 h le vendredi couvre samedi 3 h) | Jour civil courant |
| Présence inconnue | Une personne indisponible n'est pas dans la zone : avec « toutes présentes », elle bloque l'envoi | La compter présente |
| API coupée avec l'exclusion | Sans réponse ni confirmation à l'échéance, `no_confirmation` décide : `allow_unmarked` (défaut) envoie l'alerte d'un objet dont la marque est inconnue | `suspend` : rien n'est envoyé sans confirmation ni réponse (strict) |
| Objet encore dans aucune revue connue | Attendre le message de la revue qui le liste | Interroger l'API par objet : elle répond 404 jusqu'à ce que Frigate publie ce message, et toujours pour un objet qu'aucune revue ne prend, avec un avertissement au journal à chaque fois ; elle retrouvait une revue dont HA avait manqué les messages |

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
  vide alors que le blueprint applique le défaut. Une règle écrite en YAML
  sans téléphone (`devices: []`) est chargée : elle n'envoie rien (statut
  `no phone`, cas R6 des tests).
- Une caméra dont l'entité est indisponible n'est pas notifiée (jamais
  d'élargissement de la sélection).
- Deux automatisations qui visent le même téléphone et la même revue
  partagent la notification (même `tag`) mais sonnent chacune.
- Aucune reprise après un redémarrage de HA (v1) : une attente ou une mise à
  jour différée en cours est abandonnée. L'état conservé évite seulement de
  sonner deux fois ; le message suivant de la revue (mise à jour, fin) la
  traite à nouveau. De même pour une revue dont les messages ont été manqués
  (HA arrêté, automatisation désactivée ou file pleine) : elle est traitée à
  son message suivant, au plus tard sa fin (présence plus `cutoff_time`) ; si
  sa fin a aussi été manquée, elle n'est jamais notifiée.
- iOS réel (15/12) : une notification de test ouvre la page `review_url` dans
  l'application et l'aperçu dans Safari. Restent à vérifier sur les appareils,
  Android compris : remplacement, retrait, son critique et `entity_id:`.
- Android, à vérifier : après un balayage de la notification, une
  actualisation silencieuse (`alert_once`) recrée une notification qui peut
  sonner. Hypothèse non testée ; désactiver `silent_updates` l'évite.
- Niveau de preuve : testé dans un Home Assistant 2026.12.2 jetable, avec une
  API Frigate simulée d'après le code de Frigate 0.18.4, des téléphones
  simulés et BP1 simulé par ses messages ([tests](frigate_smart_notifications-tests.md)) ;
  ni Frigate réel, ni BP1 réel couplé, ni téléphone réel.
