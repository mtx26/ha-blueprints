# Tests de BP1

## Lancer

```sh
tests/run.sh            # tous les groupes, puis la panne MQTT (quelques minutes)
tests/run.sh api,scope  # des groupes : contract, api, scope, consumer, reload ; ou outage seul
tests/run.sh real       # contre un vrai Frigate 0.18.4 jetable
```

Il faut Docker. Au premier lancement, le script télécharge deux fichiers épinglés par SHA-256 dans `tests/.cache/` : l'intégration Frigate 5.16.0 et `hass-web-proxy-lib` 0.0.8. Les images par défaut sont `ghcr.io/home-assistant/home-assistant:2026.12.2`, `eclipse-mosquitto:2.1.2` (épinglée par empreinte) et, pour `real`, `ghcr.io/blakeblackshear/frigate:0.18.4`. Les variables `HA_IMAGE`, `MQTT_IMAGE` et `FRIGATE_IMAGE` les remplacent.

Chaque lancement crée un réseau Docker `--internal` nommé `bp1-test-<pid>` (ou `$BP1_RUN`), sans port publié. Il y lance deux conteneurs, plus Frigate pour `real`, avec des volumes temporaires. Le `trap` de sortie supprime le tout. Les conteneurs ne joignent ni Internet ni une instance réelle ; seuls le téléchargement initial et `docker pull` y accèdent.

Sortie : `mqtt-trace.txt`, la trace du broker de test (heure UTC, QoS, retain tel que publié, topic, charge utile avec le texte de l'IA remplacé par sa longueur), dans `$BP1_OUT` ou un dossier temporaire affiché à la fin. La CI la garde en artefact `bp1-mqtt-trace`.

## Composants

- `ha/config/` : configuration Home Assistant minimale. Le script y ajoute le blueprint, l'intégration Frigate et le paquet d'exemple [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml), seulement redirigé vers les instances de test.
- `ha/custom_components/bp1_test/` : fixture de test, à ne jamais installer ailleurs. Elle crée les entrées MQTT et Frigate. Elle simule deux API Frigate 0.18.4 (`127.0.0.1:5000`, préfixe `frigate`, caméras `front`, `garden`, `yard` ; `127.0.0.1:5001`, préfixe `frigate2`, caméras homonymes `front`, `garden`) et expose une API de pilotage (`127.0.0.1:5099`). Les réponses suivent les sources de Frigate 0.18.4 et les captures de `fixtures/frigate-0.18.4/`. Cela vaut pour les codes, le corps `subLabel`, le POST asynchrone et le cache nginx de 5 s contourné par `X-Cache-Bypass`. Des réglages injectent les pannes : POST refusé, écriture visible après n lectures, erreur de lecture, description remplacée pendant la vérification. La route `GET /api/review/event/{id}` reste simulée et journalisée : chaque cas vérifie que BP1 ne l'appelle jamais.
- `scenarios.py` : pilote exécuté dans le conteneur Home Assistant. Il publie les messages `tracked_object_update` et vérifie pour chaque cas les lectures, les POST, la sous-étiquette finale et les confirmations. À chaque confirmation, il relit Frigate comme le ferait BP2 : une confirmation qui précéderait l'état est une erreur. Chaque confirmation doit partir au plus 5 s après la publication de la description, sous l'attente de 8 s de BP2, sauf le cas du POST sans réponse (délai de 10 s du `rest_command`). Le pilote s'abonne à `#` en MQTT 5 (retain tel que publié) et écrit la trace du broker.
- `fixtures/contract-26.json` : jeu de réponses synthétiques de [#26](https://github.com/mtx26/netvue-bridge/issues/26), copié à l'identique ; BP2 rejoue le même fichier. Le contrat est décrit dans [la réponse JSON attendue](../docs/bp1.fr.md#réponse-json-attendue). Ses séquences `after_review_end` et `review_missing` attendent encore un `review_id`, que BP1 ne publie plus ([contrat MQTT](../docs/bp1.fr.md#contrat-mqtt-prefixblueprintsobjectsevaluated)) : le pilote y vérifie la marque, la confirmation et l'absence de lecture de revue.
- `check_static.py` : contrôles sans Docker, lancés par la CI (entrées du blueprint, sections comprises, mode `queued`, JSON, paquet d'exemple).

## Couverture

| Groupe | Cas rejoués |
|---|---|
| `contract` | `priority_cases` (lignes, clé dans les deux listes, configuration par défaut, autre label `car`) avec une sous-étiquette initiale vide puis `false_positive`, `write_cases` dont une autre sous-étiquette (remplacée par un rejet, laissée sinon), chacun en variantes `compact` et `spaced`. `structure_cases` avec les deux états initiaux. `sequences` dans les deux variantes. |
| `api` | Cache nginx contourné, POST visible après 3 lectures, POST jamais visible (dix relectures), POST refusé (403), lecture en erreur (500), description remplacée puis réévaluée, revue existante ou pas encore enregistrée jamais lue (aucun avertissement 404), message en double, deux corrections rapides. Description remplacée avant que l'écriture soit visible. POST appliqué mais réponse perdue (502 ou délai dépassé), avec ou sans écriture visible. Confirmation au plus 5 s après la description. |
| `scope` | Message sans caméra, caméra hors de tout périmètre, deux instances avec caméras homonymes et marque personnalisée, mauvais préfixe (404), même identifiant sur les deux instances, sélection mixte, aucune instance, instance indisponible puis revenue, nom affiché changé, identifiant d'entité changé avec ou sans sélection, caméra ajoutée après coup. Nom de caméra numérique (`123`), marques `True` et `None`, marque entourée d'espaces refusée, nom de caméra invalide venu de MQTT jamais recopié au journal. |
| `consumer` | Aucun abonné (BP2 absent), confirmation non retenue, aucune erreur au journal, journal de décision sans texte de l'IA. |
| `reload` | Automatisation arrêtée pendant une vérification avec deux descriptions en file : aucune n'est rejouée. La suivante est traitée. Démontre l'absence de reprise de la v1 : un redémarrage vide aussi la file. |
| `outage` | Broker arrêté pendant la vérification d'une écriture : un seul POST, la marque reste, puis la description suivante est traitée et confirmée après reconnexion. |
| `real` | Vrai Frigate 0.18.4 : rejet marqué, vérifié et confirmé, verdict répété, chaîne `"true"`, texte libre, acceptation qui retire la marque, autre sous-étiquette laissée par une acceptation puis remplacée par un rejet, identifiant inconnu (404). |

## Matrice des capacités ([#41](https://github.com/mtx26/netvue-bridge/issues/41), partagée avec BP2)

Home Assistant 2026.12.2, intégration Frigate 5.16.0, Frigate 0.18.4.

| Fonction | Résultat | Preuve | Repli |
|---|---|---|---|
| Sélecteur `config_entry` filtré sur `frigate` | Accepté par le blueprint ; donne l'`entry_id` | Automatisations des tests avec `frigate_instance` | — |
| Sélecteur d'entités `integration: frigate`, `domain: camera`, multiple | Accepté ; liste d'entités | Groupe `scope` | — |
| `config_entry_id(entité)` (filtre et fonction) | Donne l'instance propriétaire ; `None` pour une entité inconnue | Sélection mixte, déduction de l'instance (`bp1_contract` sans instance) | — |
| `integration_entities('frigate')` | Toutes les entités de toutes les instances, filtrées ensuite par instance | Sélection vide, caméra ajoutée, identifiant changé | — |
| Attribut `camera_name` | Nom technique ; absent si l'entité est indisponible (Frigate hors ligne ou `camera_fps` à 0) | Instance indisponible | Objets non traités |
| Attribut `client_id` | `mqtt.client_id` de Frigate, distinct du préfixe et de l'entrée | Sortie `cameras:` du pilote | — |
| Préfixe MQTT d'une instance depuis un modèle | Indisponible : l'intégration le garde dans `hass.data` | Lecture du code 5.16.0 | Entrée `mqtt_prefix` ; une erreur d'association donne 404, sans écriture |
| Actions de l'intégration pour lire un événement, une revue ou écrire une sous-étiquette | Inexistantes : seulement `export_recording`, `favorite_event`, `ptz`, `create_event`, `end_event`, `review_summarize` | `services.yaml` 5.16.0 | `rest_command` (paquet d'exemple) |
| `rest_command` avec `response_variable` | `status` et `content` (JSON décodé). HTTP ≥ 400 sans exception, avec avertissement. Délai ou connexion en échec : exception rattrapée par `continue_on_error` | Groupes `api` et `real` | — |
| Nom d'action modélisé (`rest_command.{{ api }}_event`) | Accepté | Tous les groupes | — |
| Lecture fraîche de l'API Frigate | Cache nginx de 5 s sur les réponses JSON | `nginx.conf` de l'image 0.18.4 ; premier essai `real` sans l'en-tête : décisions sur des descriptions périmées ; groupe `api` vérifie l'en-tête | En-tête `X-Cache-Bypass: 1` |
| Délai d'application du POST `sub_label` | 0,3 à 0,5 s mesurées | Groupe `real` | Relectures bornées |
| BP1 actif vu depuis BP2 | État `on`/`off` de l'automatisation via un sélecteur d'entité (décision) ; périmètre non lisible | S20 (BP2) | Marque saisie à la main dans BP1 et BP2 |
| Marque configurée partagée avec BP2 | Même valeur saisie dans `false_positive_label` des deux blueprints ; BP2 n'exclut que sa marque | `scope` (BP1 écrit `faux_positif`), S27 (BP2 exclut `faux_positif`, l'automatisation réglée sur `false_positive` ne l'exclut pas) | — |
| Persistance des exécutions en file | Aucune : arrêter l'automatisation vide la file ; un redémarrage fait de même (non rejoué) | Groupe `reload` | Aucune reprise (choix de la v1) |
| Rendu des formulaires de BP1 et BP2 dans l'interface | Captures ; échec si une section manque ou n'est pas repliée ; sections de BP1 ouvertes ensuite (bureau, téléphone). Les champs du dialogue de règle sont seulement rapportés | `tests/bp2/ui_form.sh` | — |

## Non couvert

- Import de BP1 par l'interface de Home Assistant (le blueprint est copié dans la configuration de test).
- Parcours couplé avec le vrai BP1 dans le même Home Assistant que BP2 : BP2 simule BP1 par ses messages et ses marques.
- Vraies réponses d'IA : modèle local contre fournisseur distant. Les réponses sont synthétiques (#26).
- Redémarrage réel de Home Assistant : l'arrêt de l'automatisation sert d'équivalent (groupe `reload`).
- Écriture de Frigate appliquée plus de 5 s après le POST.
