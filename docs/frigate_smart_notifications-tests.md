# Frigate smart notifications : tests

[Guide](frigate_smart_notifications.fr.md) · Script : [`tests/run_bp2.sh`](../tests/run_bp2.sh)

Tests isolés du blueprint ([#25](https://github.com/mtx26/netvue-bridge/issues/25), [#35](https://github.com/mtx26/netvue-bridge/issues/35) à [#40](https://github.com/mtx26/netvue-bridge/issues/40)). Rien ne touche une installation
réelle : réseau Docker interne, aucun port publié, aucun vrai téléphone ni
fournisseur IA, trois conteneurs au plus, supprimés à la fin avec le réseau.

## Lancer

```sh
tests/run_bp2.sh unit   # table de décision, sans réseau (~20 s)
tests/run_bp2.sh e2e    # scénarios dans un vrai Home Assistant (~10 min)
tests/run_bp2.sh all [dossier de sortie]
BLUEPRINT=<autre version> ONLY=S22,S23 tests/run_bp2.sh e2e   # rejeu ciblé (version rouge)
tests/bp2/ui_form.sh <playwright-core> <sortie>   # captures des formulaires de BP2 et BP1
```

Images : `ghcr.io/home-assistant/home-assistant:2026.12.2`,
`eclipse-mosquitto:2.1.2` épinglée par empreinte (variables `HA_IMAGE`, `MQTT_IMAGE`). Sorties :
`decisions.md`, `rows.json`, `journal.txt` (messages MQTT, appels API et
envois, horodatés), `calls.json`, `pushes.json`, `payloads.json`,
`home-assistant.log`. Le script échoue si une vérification échoue.

Doubles de test :

- **Frigate** : intégration factice (`tests/bp2/config/custom_components/frigate`,
  entités caméra avec `client_id` et `camera_name`, deux instances) et API
  simulée (`tests/bp2/runner.py`) qui suit le code de Frigate 0.18.4 :
  `review/{id}`, `event_ids`, et le cache nginx de 5 s contourné par
  `X-Cache-Bypass: 1`. Le pilote échoue si BP2 cherche une revue par objet
  (`review/event/{id}`).
- **Téléphones** : vraies entrées `mobile_app` (Pixel Android, iPhone iOS,
  Tablet, Broken qui répond 500, NoPush sans action de notification), dont
  l'URL d'envoi pointe vers le simulateur.
- **BP1** : messages `{prefix}/blueprints/objects/evaluated` du
  [contrat](bp1.fr.md#contrat-mqtt-prefixblueprintsobjectsevaluated) publié par
  BP1 ([#34](https://github.com/mtx26/netvue-bridge/issues/34)) et lu par BP2
  (#25), et sous-étiquettes posées dans l'API simulée ; une automatisation témoin
  tient lieu de BP1 pour l'état `on`/`off`.
- **Paquets** : les fichiers documentés (`examples/packages/frigate_smart_notifications.yaml`
  et l'exemple de seconde instance, sans le paquet de BP1), seule l'adresse
  de Frigate est remplacée.
- **Contrat [#26](https://github.com/mtx26/netvue-bridge/issues/26)** :
  `tests/fixtures/contract-26.json` (v4), rejoué en variante compacte et
  espacée ([réponse JSON attendue](bp1.fr.md#réponse-json-attendue)).

## Matrice des capacités

| Capacité | Version | Fonction | Preuve | Repli |
|---|---|---|---|---|
| Sections d'entrées repliables | HA 2026.12.2 | Sections « False alarm filter » et « Advanced » repliées (BP1 : « AI verdict exceptions » et « Advanced ») | `ui_form.sh` : sections repliées, puis ouvertes pour BP1 (bureau, mobile) | — |
| Sélecteur `object` répétable (`fields`, `multiple`, `label_field`) | HA 2026.12.2, frontend 20261125.5 | Règles ajoutées, modifiées, réordonnées, supprimées | `ui_form.sh` : règles listées, dialogue, nouvelle règle avec défauts ; S19 | Pas de duplication : copie en YAML |
| Défauts des champs d'objet | HA 2026.12.2 | Appliqués par le formulaire seulement | `ui_form.sh` (règle YAML sans clé : champ vide ; nouvelle règle : défauts écrits) | Le blueprint applique lui-même chaque défaut |
| Lecture des revues et événements | Intégration Frigate 5.16.0 | Aucune action de lecture | — | `rest_command` (paquet `frigate_smart_notifications.yaml`) |
| API Frigate | 0.18.4 (code source) | `review`, `event_ids`, cache nginx 5 s ; jamais `review/event` (404 tant que la revue n'a pas publié l'objet) | Simulateur, S10, S14, S21 | Non testé contre un vrai Frigate par BP2 |
| Relais de notifications de l'intégration (`NotificationsProxyView`) | Intégration Frigate 5.16.0 (code source) | Image et aperçu de revue sans connexion ; `/vod/` exige une connexion | Charge utile, S15, S26, V1, V2 | Bouton « Video » seulement avec `review_url` (Advanced Camera Card : dernière revue de la caméra, pas forcément celle notifiée) ; jamais le clip d'un objet ; non ouvert sur un vrai téléphone |
| `mobile_app` (tag, groupe, `clear_notification`, critique Android/iOS) | HA 2026.12.2 | Une notification par revue et téléphone | Charge utile, S03, S11, S15 | Non testé sur un vrai téléphone |
| `ServiceNotFound` non rattrapé par `continue_on_error` | HA 2026.12.2 | Téléphone sans action de notification | S22 (téléphone NoPush) | Envoi dans `script.frigate_smart_notifications_send`, après l'état |
| Identifiant numérique écrit par l'éditeur | HA 2026.12.2 | Clé d'état | S22 (`id: "1765700000000"`) | Clé préfixée `id_` |
| Historique (`recorder`) | HA 2026.12.2 | 16 Ko par attribut, 32 Ko par événement | — | Exclusion dans le paquet |
| Script d'envoi en file (`mode: queued`) | HA 2026.12.2 | Ordre des envois | S03, S11 (ordre des envois) ; S25 (script absent : arrêt avec erreur) | — |
| Longueur du `tag` (`apns-collapse-id`, 64 octets) | iOS | Une notification par revue | G1, G2 (pire cas) | Empreinte md5 au-delà de 64 octets |
| `trigger_variables` dans un topic MQTT | HA 2026.12.2 | Préfixe par instance | S13 (dans les deux sens) | — |
| Capteur `template` à déclencheur, attributs restaurés | HA 2026.12.2 | État conservé au redémarrage | S17, S18 | — |
| Script `parallel` + événement | HA 2026.12.2 | Minuterie sans bloquer la file | S02, S04, S08 | Aucune reprise après redémarrage (v1) |
| État `on`/`off` d'une automatisation | HA 2026.12.2 | Exclusion suspendue sans BP1 actif | S20 | — |
| Marque saisie dans les deux blueprints | — | Seule la marque réglée est exclue | S27 (`faux_positif`) | — |

## Table de décision (horloge contrôlée)

Rendue par le moteur de modèles de Home Assistant 2026.12.2 (`tests/bp2/test_decide.py`, qui écrit ce tableau dans `decisions.md`). Types : `send` = sonnerie, `ring` = nouvelle sonnerie d'une hausse de priorité, `update` = mise à jour silencieuse, `withdraw` = retrait. Lignes triées par groupe : attente (W), filtre BP1 (B), délai (D), horaires (H), présence (P), règles (R), transitions (T), corrections (X), jeu #26 (C).

| Cas | Heure | Situation | Envois (téléphone, type, niveau) | Statut des règles | Attendu |
|---|---|---|---|---|---|
| W1 | 0 s | revue sans description, attente IA | nothing | waiting | attente, minuterie à 8 s |
| W2 | 5 s | mise à jour sans description | nothing | waiting | échéance inchangée (8 s) |
| W3 | 8 s | échéance, aucune description (provider_down) | pixel send (normal) | allowed | alerte classique |
| W4 | 3 s | description reçue | pixel send (normal) | allowed | envoi immédiat avec le texte |
| W5 | 0 s | attente IA désactivée | pixel send (normal) | allowed | envoi immédiat |
| B1 | 3 s | filtre actif, description sans confirmation | nothing | waiting | attente |
| B2 | 5 s | confirmation BP1, objet sans marque | pixel send (normal) | allowed | envoi |
| B3 | 8 s | BP1 absent, no_confirmation = allow_unmarked | pixel send (normal) | allowed | envoi |
| B4 | 8 s | BP1 absent, no_confirmation = suspend | nothing | held | suspendu |
| B5 | 5 s | objet marqué et confirmé | nothing | rejected | rien |
| B6 | 8 s | filtre actif, réponse API absente (objet absent) | pixel send (normal) | allowed | jamais un rejet ; no_confirmation |
| B7 | 3 s | filtre actif, API coupée (essais épuisés), confirmation reçue, sans attente IA | nothing | held | suspendu, minuterie à 8 s |
| B8 | 8 s | même revue à l'échéance | pixel send (normal) | allowed | envoi (no_confirmation) |
| D1 | 0 min | caméra A, règle avec délai 10 min | pixel send (normal) | allowed | envoi |
| D2 | 9 min | caméra B, même règle | nothing | delay | limité |
| D3 | 11 min | caméra B | pixel send (normal) | allowed | envoi |
| D4 | 9 min | mise à jour de la revue courante | pixel update (normal) | allowed | actualisation |
| D5 | 9 min | délai par caméra, caméra B | pixel send (normal) | allowed | envoi |
| D6 | 2 min | délai par type : voiture après personne | pixel send (normal) | allowed | envoi |
| D7 | 2 min | délai par type : autre personne | nothing | delay | limité |
| D8 | 2 min | livraison (priorité) pendant le délai | pixel send (priority) | allowed | envoi prioritaire |
| D9 | 2 min | priorité sans dérogation au délai | nothing | delay | limité |
| D10 | 1 min | après une revue retirée (tous marqués) | pixel send (normal) | allowed | envoi |
| H1 | 2026-12-11 23:00 | 22:00-07:00, vendredi seul : vendredi 23 h | pixel send (normal) | allowed | envoi |
| H2 | 2026-12-12 03:00 | 22:00-07:00, vendredi seul : samedi 3 h, plage commencée vendredi | pixel send (normal) | allowed | envoi |
| H3 | 2026-12-12 07:00 | 22:00-07:00, vendredi seul : samedi 7 h, fin exclue | nothing | hours | bloqué (horaires) |
| H4 | 2026-12-12 23:00 | 22:00-07:00, vendredi seul : samedi 23 h | nothing | hours | bloqué (horaires) |
| H5 | 2026-12-11 03:00 | 22:00-07:00, vendredi seul : vendredi 3 h, plage commencée jeudi | nothing | hours | bloqué (horaires) |
| H6 | 2026-10-24 23:30 | 22:00-07:00, vendredi seul : samedi avant le changement d'heure (vendredi seul) | nothing | hours | bloqué (horaires) |
| H7 | 2026-10-25 02:30 CET | changement d'heure, samedi coché | pixel send (normal) | allowed | envoi |
| H8 | 2026-03-29 03:30 CEST | passage à l'heure d'été, samedi coché | pixel send (normal) | allowed | envoi |
| H9 | samedi 05:00 | début = fin, samedi coché | pixel send (normal) | allowed | journée complète |
| H10 | samedi 12:00 | livraison hors horaires | pixel send (priority) | allowed | envoi prioritaire |
| H11 | 23:00 | heures écrites sans guillemets (22:00:00 lu en secondes) | pixel send (normal) | allowed | plage respectée, envoi |
| H12 | 12:00 | mêmes heures, hors plage | nothing | hours | hors heures |
| P1 | - | « personne présente » requis, Alice à la maison | nothing | presence | bloqué (présence) |
| P2 | - | livraison, Alice à la maison | pixel send (priority) | allowed | envoi prioritaire |
| P3 | - | Alice indisponible | pixel send (normal) | allowed | envoi (inconnue = absente) |
| P4 | - | « au moins une présente » dans zone.work, Bob au travail | pixel send (normal) | allowed | envoi |
| R1 | vendredi | règle bloquée (lundi) + règle autorisée | pixel send (normal) | hours, allowed | envoi par la règle autorisée |
| R2 | - | deux règles de même niveau | pixel send (normal) | allowed, allowed | contenu de la première, son critique de la seconde |
| R3 | vendredi | Pixel autorisé, Tablet bloqué (lundi) | pixel send (normal) | allowed, hours | Pixel seul |
| R4 | - | revue mixte, personne marquée, voiture prioritaire hors règle | nothing | rejected | rien |
| R5 | - | objet marqué avec livraison + autre personne | pixel send (normal) | allowed | niveau normal |
| R6 | vendredi | règle sans téléphone (`devices: []`) + règle autorisée | pixel send (normal) | no phone, allowed | statut no phone, envoi par l'autre |
| R7 | 0 s | règle normale en premier + règle prioritaire, même téléphone | pixel send (priority) | allowed, allowed | niveau prioritaire, contenu de la règle prioritaire |
| T1 | 0 s | description normale | pixel send (normal) | allowed | send |
| T2 | 10 s | hausse de priorité (livraison) | pixel ring (priority) | allowed | ring |
| T3 | 20 s | même description en double | nothing | allowed | rien |
| T4 | 30 s | retour au niveau normal | pixel update (normal) | allowed | update |
| T5 | 40 s | seconde hausse de priorité | pixel update (priority) | allowed | update |
| T7 | 10 s | hausse, renotification désactivée | pixel update (priority) | allowed | actualisation silencieuse |
| T10 | 1 s | changement à moins de 2 s | nothing | allowed | reporté à 2 s |
| X1 | 60 s | correction tardive, une personne sur deux marquée | pixel update (normal) | allowed | conservée |
| X2 | 90 s | les deux personnes marquées | pixel withdraw | rejected | retrait |
| X3 | 90 s | réponse API incomplète | pixel update (normal) | allowed | conservée |
| X4 | vendredi | personnes toutes marquées, voiture d'une autre règle hors horaires | nothing | rejected, hours | conservée |
| X5 | 90 s | mode autonome, tout marqué | pixel update (normal) | allowed | conservée |
| C1 | - | #26 cas 1 (filtre) : `{"description": "Passage", "person": true}` | pixel send (normal) | allowed | admissible, niveau normal |
| C2 | - | #26 cas 2 (filtre, objet marqué) : `{"description": "Ombre", "person": false}` | nothing | rejected | objet écarté (marqué) |
| C3 | - | #26 cas 3 (autonome, objet marqué) : `{"description": "Ombre", "person": false}` | pixel send (normal) | allowed | admissible (le mode autonome ignore les marques) |
| C4 | - | #26 cas 4 (filtre) : `{"description": "Incertain", "person": "true"}` | pixel send (normal) | allowed | admissible, niveau normal ; la chaîne n'est pas convertie |
| C5 | - | #26 cas 5 (filtre, objet marqué) : `{"description": "Dépôt", "person": false, "delivery": true}` | nothing | rejected | écarté, aucune priorité venant de cet objet |
| C6 | - | #26 cas 6 (filtre) : `{"description": "Dépôt", "person": false, "delivery": true}` | pixel send (priority) | allowed | admissible, niveau prioritaire |
| C7 | - | #26 cas 7 (filtre) : `{"description": "Colis", "delivery": "true"}` | pixel send (normal) | allowed | admissible, niveau normal (chaîne) |
| C8 | - | #26 cas 8 (filtre) : `{"description": "Quelqu'un"}` | pixel send (normal) | allowed | admissible, niveau normal |
| C9 | - | #26 cas 9 (filtre) : `Une personne passe.` | pixel send (normal) | allowed | admissible, texte affiché, niveau normal |

Contrôles hors table, dans le même script : `V1` (sans `review_url`, seul
le bouton « Live » ; le clic ouvre l'aperçu de la revue), `V2` (le bouton
« Video » ouvre la page des revues de la caméra), `G1` (`tag` court : 8
derniers caractères de l'instance), `G2` (pire cas : `tag` de 64 octets au
plus), `T6` (une priorité est critique si la règle le demande), `T8` et `T9`
(`silent_updates` désactivé : aucune mise à jour ordinaire, mais une hausse de
priorité sonne encore), et les quatre cas `structure_cases` du jeu #26 (texte
affiché), en variantes compacte et espacée.

## Scénarios de bout en bout

Home Assistant 2026.12.2 réel, Mosquitto, API Frigate simulée et téléphones Companion simulés (`tests/bp2/runner.py`). Tableau trié par numéro ; S17 à S19 sont joués en dernier, car ils redémarrent Home Assistant. Types : `ring` = sonnerie, `critical` = sonnerie critique, `update` = mise à jour silencieuse, `withdraw` = retrait.

| Scénario | Critères | Envois horodatés depuis le début du scénario (téléphone, type) | Statut des règles | Résultat |
|---|---|---|---|---|
| S00 Import : automatisations et exemples chargés | #35 #36 import, validation des entrées | {"bp1_stub": "on", "std": "on", "excl": "on", "excl_mark": "on", "1765700000000": "on", "example_standalone": "off", "example_with_object_filter": "off"} |  | testé |
| S01 Description à 3 s, sans filtre | #37 #25 délai unique | 3.0 s Pixel ring; 3.0 s iPhone ring; 3.0 s Broken ring | allowed, no match | testé |
| S02 Fournisseur IA absent (provider_down) | #26 provider_down, mode sans IA, 8 s | 8.1 s Pixel ring; 8.1 s iPhone ring; 8.1 s Broken ring | allowed, no match | testé |
| S03 Doublons MQTT et priorités | #39 normale → prioritaire → doublon → normale → prioritaire | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.0 s Broken ring; 3.0 s Pixel critical; 3.0 s iPhone critical; 3.0 s Broken critical; 7.0 s Pixel update; 7.0 s iPhone update; 7.0 s Broken update; 10.0 s Pixel update; 10.0 s iPhone update; 10.0 s Broken update | allowed, no match | testé |
| S04 Actualisations à moins de 2 s | #25 min_update_interval | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.0 s Broken ring; 3.0 s Pixel update; 3.0 s iPhone update; 3.0 s Broken update; 5.1 s Pixel update; 5.1 s iPhone update; 5.1 s Broken update | allowed, no match | testé |
| S05 Détection promue en alerte | #25 passage de détection à alerte | 2.0 s Pixel ring; 2.0 s iPhone ring; 2.0 s Broken ring | allowed, no match | testé |
| S06 Délai commun : 0 puis 9 min, puis 11 min | #38 deux caméras, horloge contrôlée | 6.1 s Tablet ring | no match, allowed | testé |
| S07 Filtre actif : description 3 s, confirmation BP1 5 s | #25 horloge, #34 contrat | 5.0 s Pixel ring | allowed | testé |
| S08 Filtre actif, BP1 absent | #25 no_confirmation par défaut, 8 s | 8.1 s Pixel ring | allowed | testé |
| S09 Filtre actif, objet marqué et confirmé | #26 bp2_cases rejected | nothing sent | rejected | testé |
| S10 Ordre inversé : confirmation et description avant la revue | #37 objet pas encore dans une revue publiée, aucune lecture de revue | 2.0 s Pixel ring | allowed | testé |
| S11 Correction tardive après la fin : retrait par appareil | #26 after_review_end, #39 retrait | 0.1 s Pixel ring; 3.0 s Pixel update; 5.0 s Pixel withdraw; 7.0 s Pixel ring | allowed | testé |
| S12 Mode autonome : marque ignorée, jamais de retrait | #26 bp2_cases exclude_marked false | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.1 s Broken ring; 2.0 s Pixel update; 2.0 s iPhone update; 2.0 s Broken update | allowed, no match | testé |
| S13 Même caméra sur deux instances, dans les deux sens (personne de l'instance b : seule l'automatisation de b envoie) | #37 deux instances, caméras homonymes | 0.1 s Pixel ring; 0.1 s iPhone ring; 0.1 s Broken ring | allowed, no match | testé |
| S14 Panne de l'API Frigate | #40 panne API, reprises bornées | 8.1 s Pixel ring; 8.1 s iPhone ring; 8.1 s Broken ring | allowed, no match | testé |
| S15 Charges utiles Companion | #39 tag, revue exacte, boutons | 0.0 s Pixel critical; 0.1 s iPhone critical; 0.1 s Broken critical | allowed, no match | testé |
| S16 Jeu #26 : variantes compact et spaced | #26 bp2_cases, structure_cases | 18 bp2_cases + 8 structure_cases |  | testé |
| S17 Avant redémarrage : envoi, puis attente en cours | #35 #39 conservation | 0.3 s Pixel ring; 0.3 s iPhone ring; 0.4 s Broken ring | allowed, no match | testé |
| S18 Après redémarrage | #35 #39 état conservé, aucune reprise (v1) | 3.0 s Pixel ring; 3.1 s iPhone ring; 3.1 s Broken ring | allowed, no match | testé |
| S19 Modifier une seule règle puis recharger | #35 #36 édition, recharge | 1.2 s Pixel ring; 1.2 s iPhone ring; 1.2 s Broken ring | allowed, no match | testé |
| S20 Automatisation BP1 désactivée : exclusion suspendue | #35 #41 détection de BP1 (état on/off) | 0.1 s Pixel ring | allowed | testé |
| S21 Cache nginx de Frigate (5 s) | lectures avec X-Cache-Bypass | 1 reads |  | testé |
| S22 Id numérique, téléphone sans notify | identifiant d'automatisation numérique, téléphone sans action de notification | 0.0 s Pixel ring | allowed | testé |
| S23 Plus de 30 revues, revue ancienne inconnue | plafond de 30 revues, revue inconnue terminée | 0.1 s Pixel ring; 0.1 s iPhone ring; 0.1 s Broken ring | allowed, no match | testé |
| S24 Caméra nommée « 5 » | noms de caméra numériques | 0.0 s Pixel ring | allowed | testé |
| S25 Script d'envoi absent | script d'envoi absent : arrêt avec erreur | nothing sent |  | testé |
| S26 Confirmation BP1 pendant une détection, puis promotion | #37 confirmation gardée jusqu'à la promotion | 2.1 s Pixel ring | allowed | testé |
| S27 Marque personnalisée partagée avec BP1 | #41 marque faux_positif dans BP1 et BP2 | 0.2 s Pixel ring (automatisation réglée sur false_positive) ; Tablet rien (réglée sur faux_positif), même après 8 s | rejected | testé |
| S28 Confirmation BP1 avant le message de description | #37 confirmation puis description | 2.1 s Pixel ring (à la confirmation, avant la description à 4 s) ; objet marqué : rien | allowed | testé |

## Appels à l'API simulée

`calls.json` et `journal.txt` listent chaque lecture. Dernier passage :
198 lectures, toutes avec `X-Cache-Bypass: 1` sauf les deux de la
vérification du cache simulé (S21), aucune recherche de revue par objet,
5 réponses en erreur attendues (API coupée en S14 : 5 essais au plus, puis
l'alerte classique à 8 s).

## Résultat

Dernier passage complet (`tests/run_bp2.sh all`, 2026-12-16) : 94
vérifications de la table de décision et 95 vérifications de bout en bout
réussies, mêmes envois et mêmes statuts de règles qu'avant le retrait de la
recherche de revue par objet, aucune erreur dans le journal de Home
Assistant hormis les échecs attendus des téléphones Broken (500) et NoPush
(aucune action de notification) et de l'arrêt voulu de S25 (script d'envoi
absent), conteneurs et réseau supprimés. « Testé » signifie testé dans cet
environnement isolé.

Rejeu rouge de la version précédente (`BLUEPRINT=<ancienne version>
ONLY=... tests/run_bp2.sh e2e`, et table de décision) : B7, G1, G2, V1, V2,
S15, S22 à S26 échouent, puis passent avec la version actuelle. Versions
modifiées pour rejeter les nouveaux scénarios : S27 échoue si BP2 ignore la
marque réglée (`false_positive` en dur) ou prend toute sous-étiquette pour la
marque ; S28 si la confirmation est ignorée ou effacée par le message de
description ; S13 si les topics ignorent le préfixe de l'instance. La
version qui cherchait la revue d'un objet (`review/event/{id}`) échoue en
S10 et au contrôle final du pilote : deux 404 pour une description et une
confirmation arrivées avant la revue.

## Limites

- Ni Android ni iOS réels : remplacement par `tag`, retrait, son critique,
  `entity_id:` et ouverture de la vidéo (authentifiée) restent à vérifier sur
  les appareils.
- Frigate et l'IA sont simulés d'après le code de Frigate 0.18.4 et le
  contrat #26 ; aucun Frigate réel dans ces tests.
- BP1 est simulé par ses messages (#34) et ses marques ; l'essai avec le
  vrai BP1 reste à faire.
- L'horloge contrôlée ne couvre que la table de décision ; les délais de
  bout en bout (10 min) sont rejoués en décalant l'état conservé.
