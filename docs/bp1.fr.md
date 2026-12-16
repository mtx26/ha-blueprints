# Frigate – AI false alarm filter (BP1, filtrage IA des faux positifs)

[English](bp1.en.md) · Blueprint : [`blueprints/automation/frigate_false_positive_filter.yaml`](../blueprints/automation/frigate_false_positive_filter.yaml)

Ce blueprint d'automatisation lit le verdict JSON que l'IA de Frigate enregistre pour chaque objet suivi. Il pose ou retire la sous-étiquette `false_positive`, vérifie l'écriture, puis publie une confirmation MQTT. Il n'envoie aucune notification et fonctionne sans Netvue Bridge et sans le blueprint de notifications (BP2).

## Prérequis

| Élément | Version testée | Rôle |
|---|---|---|
| Home Assistant | 2026.12.2 | `min_version` déclarée : 2025.4 (portée des variables), non testée |
| Intégration Frigate (Marketplace, ex-HACS) | 5.16.0 | Sélecteurs d'instance et de caméras |
| MQTT dans Home Assistant | — | Même broker que Frigate |
| Frigate | 0.18.4 | Descriptions IA par objet en JSON (voir ci-dessous) |
| Paquet `rest_command` | [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml) | Lecture de l'événement, écriture de la sous-étiquette |

L'intégration Frigate n'expose aucune action pour lire un événement ou modifier sa sous-étiquette. Le paquet `rest_command` est donc obligatoire, en YAML, une fois par instance Frigate.

1. Copier le paquet dans `config/packages/`. Activer les paquets dans `configuration.yaml` (`homeassistant: packages: !include_dir_named packages`).
2. Remplacer `http://frigate.example:5000` par l'adresse interne de Frigate, joignable par Home Assistant seulement. Pour une seconde instance, dupliquer le bloc avec un autre préfixe de noms, par exemple `frigate2_api_`.
3. Redémarrer Home Assistant.
4. Importer le blueprint (bouton ci-dessous, ou **Paramètres › Automatisations et scènes › Blueprints › Importer un blueprint** avec l'URL `https://github.com/mtx26/ha-blueprints/blob/main/blueprints/automation/frigate_false_positive_filter.yaml`), puis créer une automatisation. Le formulaire est en anglais.

[![Importer le blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_false_positive_filter.yaml)

Le port 5000 de Frigate n'est pas authentifié et doit rester interne. Le port 8971 exige un jeton JWT à durée limitée, que `rest_command` ne sait pas renouveler. La commande de lecture envoie `X-Cache-Bypass: 1` : sans cet en-tête, le nginx de Frigate 0.18.4 renvoie des réponses JSON vieilles de 5 s au plus, et BP1 jugerait une description ou une marque périmée.

### Côté Frigate

Frigate gère le fournisseur, le modèle, le prompt et le schéma JSON. Chaque réponse doit suivre la [réponse JSON attendue](#réponse-json-attendue). Configuration de l'IA dans Frigate et exemple de prompt : [guide de Netvue Bridge](https://github.com/mtx26/netvue-bridge/blob/main/docs/frigate-ia.md#réponse-json-lue-par-les-blueprints) ; jeu de réponses synthétiques : [#26](https://github.com/mtx26/netvue-bridge/issues/26) et [`tests/fixtures/contract-26.json`](../tests/fixtures/contract-26.json).

### Réponse JSON attendue

Contrat partagé par BP1 et BP2. Frigate enregistre la réponse de l'IA comme description de l'objet. Les blueprints décident d'après ses booléens, jamais d'après la phrase.

| Champ | Lu par | Sens | Absent ou invalide |
|---|---|---|---|
| `description` (chaîne, obligatoire) | BP1, BP2 | Phrase affichée dans la notification (BP2) | Réponse non conforme : BP1 conserve l'objet ; BP2 n'affiche que les objets, comme une alerte classique, et ne donne aucune priorité |
| Nom exact de la classe Frigate de l'objet : `person`, `car`, `dog`… (booléen) | BP1 | `false` : faux positif, l'objet est marqué ; `true` : la marque est retirée | Pas de verdict : l'objet est conservé |
| Clés de `priority_accept_fields` et `priority_reject_fields` (booléens) | BP1 | `true` accepte ou rejette l'objet avant le verdict de sa classe | Ignorées |
| Clés de `priority_fields` d'une règle, `delivery` par défaut (booléens) | BP2 | `true` rend la notification prioritaire | Pas de priorité |

- Seuls les booléens JSON comptent : `"true"`, `1` ou `null` ne valent rien. Les clés respectent la casse.
- Un JSON compact ou indenté est accepté. Un JSON invalide ou entouré de balises de code ne compte pas : BP1 conserve l'objet, BP2 garde le texte de l'alerte classique. Une phrase libre (pas du JSON) ne donne aucun verdict ; BP2 l'affiche telle quelle.
- Le message MQTT `{prefix}/tracked_object_update` (type `description`) ne porte ni la classe ni la sous-étiquette de l'objet : les blueprints les lisent dans l'événement (`GET /api/events/{id}`).

## Entrées

Le formulaire est en anglais ; le tableau donne sa section, son libellé et la clé YAML. Seule la section « Frigate » est ouverte : choisir l'instance suffit, les autres sections sont repliées et leurs valeurs par défaut conviennent à une instance Frigate laissée telle qu'installée. Les sections ne changent pas les clés : une automatisation existante reste valide sans modification.

| Section | Libellé du formulaire | Clé | Défaut | Rôle |
|---|---|---|---|---|
| Frigate | Frigate instance | `frigate_instance` | vide | Entrée de l'intégration Frigate. Obligatoire sans caméra choisie. Sinon déduite des caméras. |
| Frigate | Cameras (optional) | `cameras` | `[]` | Caméras de l'intégration Frigate. Vide : toutes les caméras de l'instance, y compris celles ajoutées plus tard. |
| AI verdict exceptions (optional), repliée | Never mark when one of these keys is true | `priority_accept_fields` | `[]` | Clés JSON : une seule à `true` accepte l'objet (et retire la marque). |
| AI verdict exceptions | Always mark when one of these keys is true | `priority_reject_fields` | `[]` | Clés JSON : une seule à `true` rejette l'objet, sauf acceptation prioritaire. |
| Advanced, repliée | MQTT topic prefix | `mqtt_prefix` | `frigate` | `mqtt.topic_prefix` de cette instance. |
| Advanced | REST commands name | `api_connection` | `frigate_api` | Préfixe des deux `rest_command` de cette instance : `<nom>_event`, `<nom>_sub_label`. Minuscules, chiffres et `_` seulement. |
| Advanced | Sub label of a false alarm | `false_positive_label` | `false_positive` | Sous-étiquette posée. Au plus 100 caractères, ni nombre, ni espace au début ou à la fin. Saisir la même valeur dans BP2 (`false_positive_label`). |
| Advanced | Log each decision | `debug` | `false` | Journal `info` de chaque décision, sans texte de l'IA. Pour le voir, régler `logger: logs: blueprints: info`. |

Exemple : [`examples/automation.yaml`](../examples/automation.yaml). Une seule automatisation doit marquer une caméra donnée.

### Pourquoi pas un seul champ Frigate ?

Netvue Bridge lit tout depuis son propre serveur ; un blueprint ne peut lire que ce que Home Assistant lui montre. Deux limites de Home Assistant (2026.12.2, intégration Frigate 5.16.0) obligent à garder le préfixe MQTT et le nom des `rest_command`, repliés dans « Advanced » :

1. **Un modèle ne lit d'une entrée d'intégration que `domain`, `title`, `state`, `source`, `disabled_by` et `pref_disable_polling`.** Ni l'URL de Frigate ni son préfixe MQTT. L'intégration garde le préfixe en interne et ne l'expose dans aucun attribut d'entité (`client_id` est le `mqtt.client_id`, pas le préfixe).
2. **L'intégration Frigate n'a aucune action pour lire un événement ou une revue, ni pour écrire une sous-étiquette.** Ses actions : `export_recording`, `favorite_event`, `ptz`, `create_event`, `end_event`, `review_summarize`. D'où les `rest_command` du paquet, que Home Assistant ne sait pas relier à une instance.

Un `rest_command` de plus pourrait lire le préfixe dans `/api/config` de Frigate, comme le fait l'intégration. Mais le sujet d'un déclencheur MQTT est fixé au chargement de l'automatisation : il faudrait s'abonner à `+/tracked_object_update` (tous les préfixes du broker) et faire un appel REST de plus par message, et le nom des `rest_command` resterait à saisir pour une seconde instance. Non retenu : rien à gagner pour une instance laissée par défaut, qui n'a rien à toucher.

## Fonctionnement

À chaque message `{mqtt_prefix}/tracked_object_update` de type `description` :

1. **Périmètre.** L'automatisation vise une seule instance. Des caméras de plusieurs instances, ou aucune instance, suspendent toute lecture et écriture, avec un avertissement. Une caméra choisie puis introuvable (identifiant d'entité changé, entité supprimée ou indisponible) est exclue, sans jamais élargir la sélection. Un avertissement la nomme. Le nom technique vient de l'attribut `camera_name` : une entité indisponible n'en a pas, ses objets ne sont pas traités. L'intégration rend une caméra indisponible quand Frigate est hors ligne ou que la caméra ne reçoit plus d'images (`camera_fps` à 0).
2. **Lecture.** `GET /api/events/{id}` sur la connexion de l'instance. L'identifiant, la caméra et sa concordance avec le message sont vérifiés avant toute écriture. Le verdict est lu dans `data.description`, la version enregistrée, jamais dans le message : un ancien message arrivé en retard juge la dernière réponse.
3. **Décision.** Première règle satisfaite :

   | Ordre | Condition | Décision |
   |---|---|---|
   | 1 | Un champ de `priority_accept_fields` vaut le booléen `true` | Accepter |
   | 2 | Un champ de `priority_reject_fields` vaut le booléen `true` | Rejeter |
   | 3 | La clé égale à la classe de l'objet vaut `true` ou `false` | Accepter ou rejeter |
   | 4 | Sinon, ou si la description n'est pas un objet JSON avec une chaîne `description` | Conserver |

   Seuls les booléens JSON comptent : `"true"`, `1` ou `null` ne valent rien. Les clés respectent la casse.
4. **Écriture.**

   | Décision | Sous-étiquette | Action |
   |---|---|---|
   | Rejeter | vide ou autre valeur | `POST /api/events/{id}/sub_label` avec la marque (une autre valeur est remplacée) |
   | Accepter | la marque | `POST` avec `""`, ce qui la remet à vide |
   | Autre cas | vide ou la marque | Rien |
   | Accepter ou conserver | autre valeur | Rien (ligne de debug) |

5. **Vérification.** Frigate applique le POST de façon asynchrone : environ 0,3 à 0,5 s mesurées sur Frigate 0.18.4. BP1 relit l'événement toutes les 0,5 s, dix fois au plus, jusqu'à voir la valeur attendue. Ensuite seulement, il vérifie que la description n'a pas changé : l'évaluation suivante part ainsi d'une marque déjà appliquée. Un refus (HTTP 4xx) arrête tout de suite. Une erreur 5xx ou une absence de réponse peuvent cacher une écriture appliquée : BP1 relit aussi dans ce cas. Une écriture jamais visible ou une description remplacée arrêtent le traitement sans confirmation et sans nouveau POST. Le message de la nouvelle description relance une évaluation. Une écriture appliquée plus de 5 s après la réponse du POST reste un cas non couvert.
6. **Confirmation.** Voir le contrat ci-dessous.

Les exécutions sont en file (`mode: queued`, 100 au plus) : chacune relit Frigate et ne confirme qu'un état relu.

## Contrat MQTT `{prefix}/blueprints/objects/evaluated`

Contrat publié par BP1 ([#34](https://github.com/mtx26/netvue-bridge/issues/34)) et lu par BP2 ([#25](https://github.com/mtx26/netvue-bridge/issues/25)).

- **Topic** : `{mqtt_prefix}/blueprints/objects/evaluated`, avec le préfixe de l'instance (`frigate/blueprints/objects/evaluated` par défaut).
- **QoS 1, `retain: false`.** Un abonné arrivé plus tard ne reçoit rien.
- **Charge utile** : un objet JSON, exactement ces deux clés.

  ```json
  {"event_id": "1797253886.085976-nid8x7", "camera": "front"}
  ```

  | Clé | Type | Sens |
  |---|---|---|
  | `event_id` | chaîne | Identifiant Frigate de l'objet évalué |
  | `camera` | chaîne | Nom technique Frigate de la caméra, lu dans l'événement |

- **Pas d'identifiant de revue.** Frigate 0.18.4 n'enregistre la revue qui contient un objet qu'en publiant cette revue sur `{prefix}/reviews` : à son début, à certains changements (par exemple alerte, plus d'objets à la fois, sous-étiquette, première vignette) et à sa fin. Un objet qui rejoint une revue en cours attend la publication suivante ; jusque-là, `GET /api/review/event/{id}` répond 404, et toujours pour un objet qu'aucune revue ne prend (immobile, hors des zones requises). Un abonné qui a besoin de la revue lit `{prefix}/reviews`, comme BP2. Les versions précédentes envoyaient aussi `review_id`, lu par cette requête, donc souvent `null` ; BP2 ne le lit plus.

- **Quand.** Après chaque évaluation dont l'état est vérifié dans Frigate : marque posée ou retirée puis relue, marque déjà correcte, verdict inconnu, autre sous-étiquette laissée par une acceptation ou une conservation. Le message part aussi pour une correction tardive, après la fin de la revue.
- **Jamais** si l'événement est illisible ou hors périmètre, si le POST est refusé, si l'écriture n'est pas visible après dix lectures, ou si la description a changé pendant la vérification. La description suivante est alors évaluée et confirmée.
- **Garanties pour l'abonné.** À la réception, une lecture de l'événement montre déjà l'état confirmé. Les messages peuvent arriver en double, avant que Frigate inscrive l'objet dans une revue, ou plusieurs fois pour le même objet. Ils ne contiennent ni verdict ni texte de l'IA. L'abonné relit l'état dans Frigate (`GET` avec `X-Cache-Bypass: 1`) et compare la sous-étiquette à la marque configurée.
- BP1 n'attend aucun accusé de réception et n'impose aucun délai. Sans abonné, le marquage fonctionne pareil.

## Limites et choix par défaut

- **Préfixe MQTT et connexion saisis à la main** pour une instance non par défaut : voir [Pourquoi pas un seul champ Frigate ?](#pourquoi-pas-un-seul-champ-frigate-). Une erreur d'association reste sans écriture : un identifiant d'une autre instance renvoie 404.
- **BP1 actif.** BP1 ne publie aucun état de présence. Une automatisation désactivée n'a aucun moyen de retirer un message retenu, et un message retenu signalerait à tort un BP1 actif. BP2 détecte BP1 par un sélecteur d'entité et lit l'état `on`/`off` de l'automatisation, pas son périmètre. La marque se saisit à la main dans BP1 et dans BP2.
- **Pas de reprise (choix de la v1).** Un redémarrage de Home Assistant, la désactivation ou la modification de l'automatisation vident la file : l'évaluation en cours et celles en attente sont perdues. Une description reçue pendant un arrêt, ou rejetée parce que la file est pleine, n'est pas rattrapée. Il n'y a aucun balayage de l'historique. La description suivante du même objet est traitée.
- **Sous-étiquettes écrites par Frigate.** Frigate 0.18.4 écrit lui-même `sub_label` pour la reconnaissance des visages, les plaques connues, la classification des oiseaux, les déclencheurs sémantiques et la classification d'objets personnalisée. Par décision du propriétaire ([commentaire de #34](https://github.com/mtx26/netvue-bridge/issues/34#issuecomment-7701655850)), un rejet remplace cette valeur par la marque : le nom reconnu est perdu sur un objet rejeté, et une acceptation ultérieure ne le rétablit jamais (elle ne retire que la marque). Une acceptation ou une conservation ne touche jamais une autre valeur. La reconnaissance faciale peut réécrire le nom pendant le suivi : la vérification de BP1 tombe alors en « écriture non visible », ou la marque reste effacée jusqu'à la description suivante. L'API n'a pas d'écriture conditionnelle : une écriture de Frigate entre la lecture et le POST de BP1 peut aussi être écrasée.
- **Journal.** `rest_command` écrit un avertissement pour toute réponse HTTP ≥ 400, par exemple le 404 d'un événement lu sous le préfixe d'une autre instance. BP1 journalise ses propres erreurs.
- **Interface.** Sélecteurs et validation testés par le chargement du blueprint. L'affichage du formulaire (sections, sections repliées puis ouvertes), sur bureau et sur téléphone, est capturé par `tests/bp2/ui_form.sh`, qui échoue si une section manque ou n'est pas repliée.

## Tests

`tests/run.sh` rejoue les scénarios dans un Home Assistant 2026.12.2 jetable, avec Mosquitto et deux API Frigate 0.18.4 simulées. Le tout tourne sur un réseau Docker interne sans port publié. `tests/run.sh real` fait la même chose avec un vrai Frigate 0.18.4 jetable. Détail : [`tests/README.md`](../tests/README.md).
