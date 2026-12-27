"""Decision table of BP2 (#38, #39, #26) with a controlled clock.

Renders the blueprint's decision template (variable `d`) with Home Assistant's
own template engine (the image of tests/run_bp2.sh), for chosen times, states
and Frigate data: no network, no MQTT. Writes the timed table to
<out>/decisions.md. Usage: python tests/bp2/test_decide.py [out dir]
"""
import asyncio
from datetime import datetime
import json
import sys
from zoneinfo import ZoneInfo

import yaml

from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

REPO = "/repo"
OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp"
TZ = ZoneInfo("Europe/Paris")
PIXEL, IPHONE, TABLET = "dev_pixel", "dev_iphone", "dev_tablet"
PHONES = {PIXEL: "notify.mobile_app_pixel", IPHONE: "notify.mobile_app_iphone", TABLET: "notify.mobile_app_tablet"}
CAMS = {"cam_a": "camera.front", "cam_b": "camera.garden", "cam_c": "camera.street"}
ROWS: list[str] = []
FAILED: list[str] = []


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_constructor("!input", lambda loader, node: f"<input {loader.construct_scalar(node)}>")


def decision_template() -> str:
    with open(f"{REPO}/blueprints/automation/frigate_smart_notifications.yaml") as f:
        blueprint = yaml.load(f, _Loader)
    for step in blueprint["actions"]:
        if "variables" in step and "d" in step["variables"]:
            return step["variables"]["d"]
    raise LookupError("decision template not found")


def at(text: str) -> float:
    """Timestamp of a local time 'YYYY-MM-DD HH:MM' in Europe/Paris."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S" if text.count(":") == 2 else "%Y-%m-%d %H:%M") \
        .replace(tzinfo=TZ).timestamp()


def rule(name, devices=(PIXEL,), **kw):
    return {"name": name, "devices": list(devices), **kw}


def review(cam="cam_a", objects=(("e1", "person"),), severity="alert", **kw):
    return {"camera": cam, "severity": severity, "detections": [e for e, _ in objects],
            "labels": list(dict.fromkeys(l for _, l in objects)), "end": None,
            "phones": {}, "sent": {}, **kw}


def event(label="person", desc="", sub_label=None):
    if isinstance(desc, dict):
        desc = json.dumps(desc, ensure_ascii=False)
    return {"label": label, "sub_label": sub_label, "description": desc}


class Env:
    def __init__(self, hass, template):
        self.hass, self.template = hass, template

    def decide(self, rules, rv, events, now, *, others=(), evaluated=None, exclusion=False,
               policy="allow_unmarked", api_ok=True, silent=True, rid="r1", review_url="", instance="01entryfrigate",
               hide_outside=False, late=False, object_names=None, notification_group="camera",
               android_channel="alarm_stream"):
        variables = {
            "instance": instance, "rules_in": rules, "exclusion": exclusion, "silent": silent,
            "max_wait": 8, "policy": policy, "min_interval": 2, "fp_label": "false_positive", "review_url": review_url,
            "cams": CAMS, "client_id": "frigate", "phones": PHONES, "rv": rv, "rid": rid, "events": events,
            "evaluated": evaluated or {}, "others": list(others), "now_ts": now, "api_ok": api_ok,
            "candidate": True, "hide_outside": hide_outside, "late": late, "object_names": object_names or {},
            "notification_group": notification_group, "android_channel": android_channel,
        }
        return Template(self.template, self.hass).async_render(variables)


def check(case, cond, label, d=None):
    status = "ok  " if cond else "FAIL"
    print(f"{status} {case}: {label}", flush=True)
    if not cond:
        FAILED.append(f"{case}: {label}")
        if d is not None:
            print("      why", d["why"], "actions", [(a["device"], a["kind"], a.get("level")) for a in d["actions"]])


def summary(d):
    acts = ", ".join(f"{a['device'].removeprefix('dev_')} {a['kind']}" + (f" ({a['level']})" if a.get("level") else "")
                     for a in d["actions"]) or "nothing"
    return acts, ", ".join(d["why"])


# French wording of the shared #26 dataset's expectations, for the report only.
EXPECT_FR = {
    "eligible, normal level": "admissible, niveau normal",
    "object skipped (marked)": "objet écarté (marqué)",
    "eligible (standalone mode ignores marks)": "admissible (le mode autonome ignore les marques)",
    "eligible, normal level; the string is not converted": "admissible, niveau normal ; la chaîne n'est pas convertie",
    "skipped, no priority from this object": "écarté, aucune priorité venant de cet objet",
    "eligible, priority level": "admissible, niveau prioritaire",
    "eligible, normal level (string)": "admissible, niveau normal (chaîne)",
    "eligible, text shown, normal level": "admissible, texte affiché, niveau normal",
}
GROUPS = "WBDHPRTXC"


def row(case, when, situation, d, expected):
    acts, why = summary(d)
    ROWS.append(f"| {case} | {when} | {situation} | {acts} | {why} | {expected} |")


def apply(rv, d):
    """The review as the blueprint keeps it after the decision."""
    return d["review"]


def kinds(d, device=PIXEL):
    return [a["kind"] for a in d["actions"] if a["device"] == device]


async def main():
    hass = HomeAssistant("/tmp")
    await hass.config.async_set_time_zone("Europe/Paris")
    env = Env(hass, decision_template())
    s = hass.states
    for person in ("person.alice", "person.bob"):
        s.async_set(person, "not_home")
    s.async_set("zone.home", "0", {"persons": []})
    s.async_set("zone.work", "0", {"persons": []})
    s.async_set("camera.front", "idle", {"friendly_name": "Front door"})

    p = {"description": "Passage", "person": True}

    # ------------------------------------------------ waiting, 8 s deadline
    t0 = at("2026-12-11 12:00")
    main_rule = rule("Main", objects=["person"], cooldown=0)
    d = env.decide([main_rule], review(), {"e1": event()}, t0)
    check("W1", d["why"] == ["waiting"] and d["timer"] == t0 + 8, "no description: wait, timer at 8 s", d)
    row("W1", "0 s", "revue sans description, attente IA", d, "attente, minuterie à 8 s")
    rv = apply(None, d)
    d = env.decide([main_rule], rv, {"e1": event()}, t0 + 5)
    check("W2", d["why"] == ["waiting"] and d["timer"] == t0 + 8, "an update does not move the deadline", d)
    row("W2", "5 s", "mise à jour sans description", d, "échéance inchangée (8 s)")
    d = env.decide([main_rule], rv, {"e1": event()}, t0 + 8)
    check("W3", kinds(d) == ["send"] and d["actions"][0]["data"]["message"] == "person", "8 s: classic alert", d)
    row("W3", "8 s", "échéance, aucune description (provider_down)", d, "alerte classique")
    d = env.decide([main_rule], rv, {"e1": event(desc=p)}, t0 + 3)
    check("W4", kinds(d) == ["send"] and d["actions"][0]["data"]["message"] == "Passage", "3 s: description", d)
    row("W4", "3 s", "description reçue", d, "envoi immédiat avec le texte")
    d = env.decide([rule("NoWait", objects=["person"], cooldown=0, wait_for_ai=False)], review(), {"e1": event()}, t0)
    check("W5", kinds(d) == ["send"], "no wait asked: at once", d)
    row("W5", "0 s", "attente IA désactivée", d, "envoi immédiat")
    # A failed read arms a retry at 2 s; the next answer wants the 8 s deadline. The review keeps the
    # time actually armed, so that the retry's run arms the deadline.
    rv = apply(None, env.decide([main_rule], review(), {}, t0, api_ok=False))
    d = env.decide([main_rule], rv, {"e1": event()}, t0 + 1)
    check("W6", d["timer"] == t0 + 8 and not d.get("arm") and d["review"]["timer"] == t0 + 2,
          "deadline later than the armed retry: not armed, the retry's time kept", d)
    row("W6", "1 s", "réponse de l'API après une lecture en échec (relance armée à 2 s)", d,
        "relance gardée (2 s), échéance non armée")
    d = env.decide([main_rule], apply(rv, d), {"e1": event()}, t0 + 2)
    check("W7", d.get("arm") and d["review"]["timer"] == t0 + 8, "the retry's run arms the 8 s deadline", d)
    row("W7", "2 s", "la relance se déclenche, toujours sans description", d, "minuterie armée à 8 s")

    # BP1 confirmation (exclusion)
    rv = apply(None, env.decide([main_rule], review(), {"e1": event()}, t0, exclusion=True))
    d = env.decide([main_rule], rv, {"e1": event(desc=p)}, t0 + 3, exclusion=True)
    check("B1", d["why"] == ["waiting"], "description without BP1 confirmation: wait", d)
    row("B1", "3 s", "filtre actif, description sans confirmation", d, "attente")
    d = env.decide([main_rule], rv, {"e1": event(desc=p)}, t0 + 5, exclusion=True, evaluated={"e1": t0 + 5})
    check("B2", kinds(d) == ["send"], "confirmation at 5 s: send", d)
    row("B2", "5 s", "confirmation BP1, objet sans marque", d, "envoi")
    d = env.decide([main_rule], rv, {"e1": event(desc=p)}, t0 + 8, exclusion=True)
    check("B3", kinds(d) == ["send"], "BP1 silent, unmarked, field 5 default: send at 8 s", d)
    row("B3", "8 s", "BP1 absent, no_confirmation = allow_unmarked", d, "envoi")
    d = env.decide([main_rule], rv, {"e1": event(desc=p)}, t0 + 8, exclusion=True, policy="suspend")
    check("B4", d["why"] == ["held"] and not d["actions"], "BP1 silent, field 5 suspend: held", d)
    row("B4", "8 s", "BP1 absent, no_confirmation = suspend", d, "suspendu")
    d = env.decide([main_rule], rv, {"e1": event(desc=p, sub_label="false_positive")}, t0 + 5, exclusion=True,
                   evaluated={"e1": t0 + 5})
    check("B5", d["why"] == ["rejected"] and not d["actions"], "marked and confirmed: nothing", d)
    row("B5", "5 s", "objet marqué et confirmé", d, "rien")
    d = env.decide([main_rule], rv, {}, t0 + 8, exclusion=True, api_ok=False)
    check("B6", kinds(d) == ["send"] and d["why"] == ["allowed"], "API answer missing: not a rejection", d)
    row("B6", "8 s", "filtre actif, réponse API absente (objet absent)", d, "jamais un rejet ; no_confirmation")
    nowait = rule("NoWait", objects=["person"], cooldown=0, wait_for_ai=False)
    rv = apply(None, env.decide([nowait], review(), {}, t0, exclusion=True, api_ok=False, evaluated={"e1": t0}))
    rv = dict(rv, retries=3)  # API retries used up: only the deadline can wake the review
    d = env.decide([nowait], rv, {}, t0 + 3, exclusion=True, api_ok=False, evaluated={"e1": t0})
    check("B7", d["why"] == ["held"] and d["timer"] == t0 + 8,
          "API down, retries used up, confirmed, no AI wait: held, timer at the deadline", d)
    row("B7", "3 s", "filtre actif, API coupée (essais épuisés), confirmation reçue, sans attente IA", d,
        "suspendu, minuterie à 8 s")
    d = env.decide([nowait], rv, {}, t0 + 8, exclusion=True, api_ok=False, evaluated={"e1": t0})
    check("B8", kinds(d) == ["send"], "at the deadline: field 5 decides (send)", d)
    row("B8", "8 s", "même revue à l'échéance", d, "envoi (no_confirmation)")

    # ------------------------------------------------ delay shared by cameras
    delay = rule("Delay", objects=["person"], cooldown=10, wait_for_ai=False)
    t = at("2026-12-11 12:00")
    first = env.decide([delay], review("cam_a"), {"e1": event()}, t)
    check("D1", kinds(first) == ["send"], "0 min cam_a: sent", first)
    row("D1", "0 min", "caméra A, règle avec délai 10 min", first, "envoi")
    sent = apply(None, first)
    d = env.decide([delay], review("cam_b", (("e2", "person"),)), {"e2": event()}, t + 9 * 60, others=[sent], rid="r2")
    check("D2", d["why"] == ["delay"] and not d["actions"], "9 min cam_b: held", d)
    row("D2", "9 min", "caméra B, même règle", d, "limité")
    d = env.decide([delay], review("cam_b", (("e2", "person"),)), {"e2": event()}, t + 11 * 60, others=[sent], rid="r2")
    check("D3", kinds(d) == ["send"], "11 min: sent", d)
    row("D3", "11 min", "caméra B", d, "envoi")
    upd = env.decide([delay], sent, {"e1": event(desc="Toujours là")}, t + 9 * 60, others=[])
    check("D4", kinds(upd) == ["update"], "current review still updated within the delay", upd)
    row("D4", "9 min", "mise à jour de la revue courante", upd, "actualisation")
    own = dict(delay, shared_cooldown=False)
    sent_own = apply(None, env.decide([own], review("cam_a"), {"e1": event()}, t))
    d = env.decide([own], review("cam_b", (("e2", "person"),)), {"e2": event()}, t + 9 * 60, others=[sent_own], rid="r2")
    check("D5", kinds(d) == ["send"], "delay per camera: other camera sent", d)
    row("D5", "9 min", "délai par caméra, caméra B", d, "envoi")
    typed = dict(delay, objects=[], cooldown_per_object=True)
    sent_t = apply(None, env.decide([typed], review("cam_a"), {"e1": event()}, t))
    d = env.decide([typed], review("cam_b", (("e2", "car"),)), {"e2": event("car")}, t + 2 * 60, others=[sent_t], rid="r2")
    check("D6", kinds(d) == ["send"], "delay per object type: a car after a person", d)
    row("D6", "2 min", "délai par type : voiture après personne", d, "envoi")
    d = env.decide([typed], review("cam_b", (("e2", "person"),)), {"e2": event()}, t + 2 * 60, others=[sent_t], rid="r2")
    check("D7", d["why"] == ["delay"], "delay per object type: another person", d)
    row("D7", "2 min", "délai par type : autre personne", d, "limité")
    prio = env.decide([delay], review("cam_b", (("e2", "person"),)),
                      {"e2": event(desc={"description": "Colis", "delivery": True})}, t + 2 * 60, others=[sent], rid="r2")
    check("D8", kinds(prio) == ["send"] and prio["actions"][0]["level"] == "priority", "priority ignores delay", prio)
    row("D8", "2 min", "livraison (priorité) pendant le délai", prio, "envoi prioritaire")
    no_skip = dict(delay, priority_ignores_cooldown=False)
    d = env.decide([no_skip], review("cam_b", (("e2", "person"),)),
                   {"e2": event(desc={"description": "Colis", "delivery": True})}, t + 2 * 60, others=[sent], rid="r2")
    check("D9", d["why"] == ["delay"], "priority without its override: held", d)
    row("D9", "2 min", "priorité sans dérogation au délai", d, "limité")
    rejected = dict(sent, sent={})  # a review whose objects were all marked keeps no delay
    d = env.decide([delay], review("cam_b", (("e2", "person"),)), {"e2": event()}, t + 60, others=[rejected], rid="r2")
    check("D10", kinds(d) == ["send"], "a withdrawn review does not hold the delay", d)
    row("D10", "1 min", "après une revue retirée (tous marqués)", d, "envoi")
    r1 = env.decide([delay], review("cam_a"), {"e1": event(sub_label="false_positive")}, t, exclusion=True,
                    evaluated={"e1": t})
    check("D11", r1["review"]["sent"] == {}, "a rejected review records no delay", r1)

    # ------------------------------------------------ hours across midnight
    night = rule("Night", objects=["person"], cooldown=0, wait_for_ai=False, start_time="22:00:00",
                 end_time="07:00:00", days=["fri"])
    for case, when, allowed, why in [
        ("H1", "2026-12-11 23:00", True, "vendredi 23 h"),
        ("H2", "2026-12-12 03:00", True, "samedi 3 h, plage commencée vendredi"),
        ("H3", "2026-12-12 07:00", False, "samedi 7 h, fin exclue"),
        ("H4", "2026-12-12 23:00", False, "samedi 23 h"),
        ("H5", "2026-12-11 03:00", False, "vendredi 3 h, plage commencée jeudi"),
        ("H6", "2026-10-24 23:30", False, "samedi avant le changement d'heure (vendredi seul)"),
    ]:
        d = env.decide([night], review(), {"e1": event()}, at(when))
        check(case, (kinds(d) == ["send"]) == allowed, why, d)
        row(case, when, f"22:00-07:00, vendredi seul : {why}", d, "envoi" if allowed else "bloqué (horaires)")
    dst = dict(night, days=["sat"])
    d = env.decide([dst], review(), {"e1": event()}, at("2026-10-25 02:30") + 3600)  # second 02:30, CET
    check("H7", kinds(d) == ["send"], "DST fall back: wall clock 02:30 CET, range started Saturday", d)
    row("H7", "2026-10-25 02:30 CET", "changement d'heure, samedi coché", d, "envoi")
    d = env.decide([dict(night, days=["sat"])], review(), {"e1": event()}, at("2026-03-29 03:30"))
    check("H8", kinds(d) == ["send"], "spring forward: 03:30 CEST Sunday, range started Saturday", d)
    row("H8", "2026-03-29 03:30 CEST", "passage à l'heure d'été, samedi coché", d, "envoi")
    allday = dict(night, start_time="08:00:00", end_time="08:00:00", days=["sat"])
    d = env.decide([allday], review(), {"e1": event()}, at("2026-12-12 05:00"))
    check("H9", kinds(d) == ["send"], "same start and end: the whole day", d)
    row("H9", "samedi 05:00", "début = fin, samedi coché", d, "journée complète")
    d = env.decide([dict(night, start_time="22:00:00", end_time="07:00:00")], review(),
                   {"e1": event(desc={"description": "Colis", "delivery": True})}, at("2026-12-12 12:00"))
    check("H10", kinds(d) == ["send"], "priority ignores the hours", d)
    row("H10", "samedi 12:00", "livraison hors horaires", d, "envoi prioritaire")
    d = env.decide([dict(night, priority_ignores_hours=False)], review(),
                   {"e1": event(desc={"description": "Colis", "delivery": True})}, at("2026-12-12 12:00"))
    check("H13", d["why"] == ["hours"] and not d["actions"], "priority without its hours override: blocked", d)
    row("H13", "samedi 12:00", "livraison hors horaires, priorité sans dérogation aux horaires", d, "bloqué (horaires)")

    # ------------------------------------------------ hide the alerts outside the hours
    ended, noon = review(end=at("2026-12-12 11:59")), at("2026-12-12 12:00")
    for case, rules, rv, ev, when, hide_outside, hidden, why in [
        ("H14", [night], ended, event(), noon, True, True, "terminée hors horaires : marquée revue"),
        ("H15", [night], ended, event(desc={"description": "Colis", "delivery": True}), noon, True, False,
         "livraison hors horaires (priorité) : gardée"),
        ("H16", [night], ended, event(), at("2026-12-11 23:00"), True, False, "terminée dans les horaires : gardée"),
        ("H17", [night], review(), event(), noon, True, False, "en cours hors horaires : pas encore"),
        ("H18", [night], dict(ended, hidden=True), event(), noon, True, False, "déjà marquée : une seule fois"),
        ("H19", [night], ended, event(), noon, False, False, "option désactivée"),
        ("H20", [dict(night, wait_for_ai=True)], dict(ended, t0=noon - 1), {}, noon, True, False,
         "description IA attendue : pas encore"),
        ("H21", [night, rule("Other", cameras=["camera.garden"], cooldown=0, wait_for_ai=False)], ended,
         event(), noon, True, True, "autre règle sans rapport (autre caméra) : marquée revue"),
        ("H22", [night, rule("Day", objects=["person"], cooldown=0, wait_for_ai=False)], ended, event(), noon, True,
         False, "une autre règle notifie : gardée"),
        ("H23", [night], dict(ended, phones={PIXEL: {"active": True, "level": "normal", "at": noon - 300}}), event(),
         noon, True, False, "notifiée avant la fin de la plage, terminée après : gardée"),
    ]:
        events = {"e1": ev} if ev else {}
        d = env.decide(rules, rv, events, when, hide_outside=hide_outside)
        check(case, d["hide"] == hidden and (not hidden or d["review"]["hidden"]), why, d)
        row(case, "samedi 12:00" if when == noon else "vendredi 23:00", why, d, "marquée revue" if hidden else "non marquée")

    # A review read again after a start, over for more than a minute: never rings, hours of its end.
    for case, end, when, label, hidden, status, why in [
        ("H24", "2026-12-11 23:00", "2026-12-11 23:05", "vendredi 23:05", False, "late",
         "relue après un démarrage, terminée dans les horaires depuis 5 min : ni envoi ni marquage"),
        ("H25", "2026-12-11 23:00", "2026-12-12 12:00", "samedi 12:00", False, "late",
         "relue hors horaires, terminée dans les horaires : gardée (horaires de sa fin)"),
        ("H26", "2026-12-11 21:00", "2026-12-11 23:00", "vendredi 23:00", True, "hours",
         "relue dans les horaires, terminée hors horaires : marquée revue (horaires de sa fin)"),
    ]:
        d = env.decide([night], review(end=at(end)), {"e1": event()}, at(when), hide_outside=True, late=True)
        check(case, d["why"] == [status] and not d["actions"] and d["hide"] == hidden and d["review"].get("late"), why, d)
        row(case, label, why, d, "marquée revue" if hidden else "non marquée, aucun envoi")

    # ------------------------------------------------ presence
    away = rule("Away", objects=["person"], cooldown=0, wait_for_ai=False, presence="none_present",
                people=["person.alice", "person.bob"])
    s.async_set("person.alice", "home")
    s.async_set("zone.home", "1", {"persons": ["person.alice"]})
    d = env.decide([away], review(), {"e1": event()}, t0)
    check("P1", d["why"] == ["presence"], "someone home: held", d)
    row("P1", "-", "« personne présente » requis, Alice à la maison", d, "bloqué (présence)")
    d = env.decide([away], review(), {"e1": event(desc={"description": "Colis", "delivery": True})}, t0)
    check("P2", kinds(d) == ["send"], "priority ignores presence", d)
    row("P2", "-", "livraison, Alice à la maison", d, "envoi prioritaire")
    d = env.decide([dict(away, priority_ignores_presence=False)], review(),
                   {"e1": event(desc={"description": "Colis", "delivery": True})}, t0)
    check("P6", d["why"] == ["presence"] and not d["actions"], "priority without its presence override: held", d)
    row("P6", "-", "livraison, Alice à la maison, priorité sans dérogation à la présence", d, "bloqué (présence)")
    s.async_set("person.alice", "unavailable")
    s.async_set("zone.home", "0", {"persons": []})
    d = env.decide([away], review(), {"e1": event()}, t0)
    check("P3", kinds(d) == ["send"], "unknown location counts as away", d)
    row("P3", "-", "Alice indisponible", d, "envoi (inconnue = absente)")
    s.async_set("person.bob", "Work")
    s.async_set("zone.work", "1", {"persons": ["person.bob"]})
    work = dict(away, presence="any_present", presence_zone="zone.work")
    d = env.decide([work], review(), {"e1": event()}, t0)
    check("P4", kinds(d) == ["send"], "zone other than home", d)
    row("P4", "-", "« au moins une présente » dans zone.work, Bob au travail", d, "envoi")
    d = env.decide([dict(work, presence="all_present")], review(), {"e1": event()}, t0)
    check("P5", d["why"] == ["presence"], "all present: Alice is not", d)
    s.async_set("person.bob", "not_home")
    s.async_set("zone.work", "0", {"persons": []})
    absent = dict(away, presence="any_absent")
    s.async_set("person.alice", "home")
    s.async_set("zone.home", "1", {"persons": ["person.alice"]})
    d = env.decide([absent], review(), {"e1": event()}, t0)
    check("P7", kinds(d) == ["send"], "at least one away: Bob is", d)
    row("P7", "-", "« au moins une absente », Alice à la maison, Bob absent", d, "envoi")
    s.async_set("person.bob", "home")
    s.async_set("zone.home", "2", {"persons": ["person.alice", "person.bob"]})
    d = env.decide([absent], review(), {"e1": event()}, t0)
    check("P8", d["why"] == ["presence"] and not d["actions"], "at least one away: both at home", d)
    row("P8", "-", "« au moins une absente », Alice et Bob à la maison", d, "bloqué (présence)")
    for person in ("person.alice", "person.bob"):
        s.async_set(person, "not_home")
    s.async_set("zone.home", "0", {"persons": []})

    # ------------------------------------------------ rules that overlap, priorities
    allowed = rule("Allowed", objects=["person"], cooldown=0, wait_for_ai=False, title="A {camera}")
    blocked = rule("Blocked", objects=["person"], cooldown=0, wait_for_ai=False, days=["mon"], title="B")
    d = env.decide([blocked, allowed], review(), {"e1": event()}, at("2026-12-11 12:00"))
    check("R1", kinds(d) == ["send"] and d["actions"][0]["data"]["title"] == "A Front door",
          "a blocked rule does not cancel an allowed one", d)
    row("R1", "vendredi", "règle bloquée (lundi) + règle autorisée", d, "envoi par la règle autorisée")
    nophone = rule("No phone", devices=(), objects=["person"], cooldown=0, wait_for_ai=False)
    d = env.decide([nophone, allowed], review(), {"e1": event()}, at("2026-12-11 12:00"))
    check("R6", d["why"] == ["no phone", "allowed"] and kinds(d) == ["send"], "a rule without phone sends nothing", d)
    row("R6", "vendredi", "règle sans téléphone (`devices: []`) + règle autorisée", d, "statut no phone, envoi par l'autre")
    plain = rule("Plain", objects=["person"], cooldown=0, title="Plain", priority_fields=[])
    urgent = rule("Urgent", objects=["person"], cooldown=0, title="Urgent", priority_fields=["delivery"])
    d = env.decide([plain, urgent], review(), {"e1": event(desc={"description": "Colis", "delivery": True})}, t0)
    a = next((a for a in d["actions"] if a["device"] == PIXEL), {})
    check("R7", a.get("level") == "priority" and a["data"]["title"] == "Urgent",
          "two rules, two levels, one phone: the higher level and its rule win", d)
    row("R7", "0 s", "règle normale en premier + règle prioritaire, même téléphone", d, "niveau prioritaire, contenu de la règle prioritaire")
    off = rule("Off", objects=["person"], cooldown=0, wait_for_ai=False, title="Off", critical="always", enabled=False)
    d = env.decide([off, allowed], review(), {"e1": event()}, t0)
    check("R8", d["why"] == ["no match", "allowed"] and kinds(d) == ["send"]
          and d["actions"][0]["data"]["title"] == "A Front door" and "push" not in d["actions"][0]["data"]["data"],
          "a disabled rule lends neither its content nor its critical sound", d)
    row("R8", "-", "règle désactivée (critique) + règle autorisée", d, "envoi par la règle autorisée seule")
    # Waits for the AI by default: honouring `enabled` is what keeps the timer off.
    off_wait = rule("OffWait", objects=["person"], cooldown=0, enabled=False)
    d = env.decide([off_wait], review(), {"e1": event()}, t0)
    check("R9", d["why"] == ["no match"] and not d["actions"] and d["timer"] is None,
          "a disabled rule alone: nothing, no wait started", d)
    row("R9", "-", "règle désactivée seule", d, "rien")
    # Buttons and tag
    nowait1 = rule("NoWait", objects=["person"], cooldown=0, wait_for_ai=False)
    d = env.decide([nowait1], review(), {"e1": event()}, t0)
    data = d["actions"][0]["data"]["data"]
    check("V1", [b["title"] for b in data["actions"]] == ["Live"] and data["url"].endswith("/notifications/r1/review_preview.gif"),
          "no review page: no Video button, touch opens the review's preview", d)
    d = env.decide([nowait1], review(), {"e1": event()}, t0, review_url="/lovelace/cameras?advanced-camera-card-action.camera_select={camera}"
                   "&advanced-camera-card-action.review")
    data = d["actions"][0]["data"]["data"]
    page = "/lovelace/cameras?advanced-camera-card-action.camera_select=cam_a&advanced-camera-card-action.review"
    check("V2", [b["title"] for b in data["actions"]] == ["Live"] and data["url"] == data["clickAction"] == page,
          "reviews page: touch opens it in the app, no duplicate Video button", d)
    livetap = rule("LiveTap", objects=["person"], cooldown=0, wait_for_ai=False, tap_action="live")
    d = env.decide([livetap], review(), {"e1": event()}, t0, review_url="/lovelace/cameras?advanced-camera-card-action.camera_select={camera}"
                   "&advanced-camera-card-action.review")
    data = d["actions"][0]["data"]["data"]
    check("V3", data["actions"][0] == {"action": "URI", "title": "Video", "uri": page} and data["url"].startswith("entity_id:"),
          "touch opens the live view: the Video button opens the reviews page", d)
    d = env.decide([dict(nowait1, live_button=False)], review(), {"e1": event()}, t0)
    data = d["actions"][0]["data"]["data"]
    check("V4", "actions" not in data and data["url"].endswith("/notifications/r1/review_preview.gif"),
          "no review page, Live button off: no button, touch still opens the preview", d)
    d = env.decide([nowait1], review(), {"e1": event()}, t0)
    check("G1", d["actions"][0]["data"]["data"]["tag"] == "frigate-" + "01entryfrigate"[-8:] + "-r1", "short tag: last 8 of the instance", d)
    long_rid = "1765700000.123456-" + "x" * 46
    d = env.decide([nowait1], review(), {"e1": event()}, t0, rid=long_rid, instance="0123456789abcdef0123456789abcdef")
    tags = {a["data"]["data"]["tag"] for a in d["actions"]}
    check("G2", len(long_rid) == 64 and tags and all(len(t) <= 64 for t in tags),
          f"worst case (32 hex instance, 64 char review id): tag {max(map(len, tags or ['']))} bytes", d)
    # Content options, each against the default rendering of the same review.
    shown = env.decide([nowait1], review(), {"e1": event(desc=p)}, t0)["actions"][0]["data"]
    d = env.decide([dict(nowait1, show_description=False)], review(), {"e1": event(desc=p)}, t0)
    check("M1", shown["message"] == "Passage" and d["actions"][0]["data"]["message"] == "person",
          "description hidden: the objects replace it", d)
    d = env.decide([dict(nowait1, show_image=False)], review(), {"e1": event(desc=p)}, t0)
    check("M2", "image" in shown["data"] and "image" not in d["actions"][0]["data"]["data"], "image hidden: no image key", d)
    d = env.decide([dict(nowait1, sound="chime", critical="never")], review(), {"e1": event()}, t0)
    data = d["actions"][0]["data"]["data"]
    check("M3", data.get("push") == {"sound": "chime"} and "channel" not in data, "custom sound, not critical", d)
    d = env.decide([dict(nowait1, message="{objects}: {description} ({level})")], review(),
                   {"e1": event(desc={"description": "Colis", "delivery": True})}, t0)
    check("M4", d["actions"][0]["data"]["message"] == "person: Colis (priority)",
          "message placeholders {objects}, {description}, {level}", d)
    # Names recognised by Frigate: they inform, they never hold a notification.
    title = lambda d: d["actions"][0]["data"]["title"] if d["actions"] else None
    two = review(objects=(("e1", "person"), ("e2", "person")))
    d = env.decide([nowait1], two, {"e1": event(sub_label="Alice"), "e2": event()}, t0)
    check("N1", title(d) == "Front door · Alice" and d["actions"][0]["data"]["message"] == "person",
          "name in the automatic title, unknown person beside", d)
    d = env.decide([nowait1], review(), {"e1": event(sub_label="false_positive")}, t0)
    check("N2", title(d) == "Front door", "the mark is not a name (exclusion off)", d)
    d = env.decide([dict(nowait1, show_names=False)], review(), {"e1": event(sub_label="Alice")}, t0)
    check("N3", title(d) == "Front door", "names hidden", d)
    d = env.decide([dict(nowait1, title="{names} ({camera})")], two,
                   {"e1": event(sub_label="Alice"), "e2": event(sub_label="Bob")}, t0)
    check("N4", title(d) == "Alice, Bob (Front door)", "{names} in a custom title", d)
    d = env.decide([nowait1], review(), {"e1": event()}, t0)
    d = env.decide([nowait1], apply(review(), d), {"e1": event(sub_label="Alice")}, t0 + 5)
    check("N5", kinds(d) == ["update"] and title(d) == "Front door · Alice", "late name: quiet update", d)
    d = env.decide([nowait1], review(), {"e1": event(sub_label="Alice")}, t0)
    check("N6", kinds(d) == ["send"], "a known person still rings", d)
    # Wording and phone settings (ha-blueprints#18): defaults above, chosen values here.
    words = dict(nowait1, objects=[], video_button_label="Vidéo", live_button_label="Direct", tap_action="live",
                 normal_label="normale", message="{objects} ({level})")
    d = env.decide([words], review(objects=(("e1", "person"), ("e2", "car"))), {"e1": event(), "e2": event("car")}, t0,
                   review_url="/page", object_names={"person": "Personne"})
    a = d["actions"][0]["data"]
    check("L1", [b["title"] for b in a["data"]["actions"]] == ["Vidéo", "Direct"] and a["message"] == "Personne, car (normale)",
          "button labels, {level} name, object names (unlisted label kept)", d)
    d = env.decide([dict(nowait1, priority_label="urgent", title="{level}")], review(),
                   {"e1": event(desc={"description": "Colis", "delivery": True})}, t0)
    check("L2", d["actions"][0]["data"]["title"] == "urgent", "{level} name of a priority", d)
    d = env.decide([nowait1], review(objects=(("e1", "person"), ("e2", "car"))), {}, t0 + 8, api_ok=False,
                   object_names={"person": "Personne", "car": "Voiture"})
    check("L3", d["actions"][0]["data"]["message"] == "Personne, Voiture",
          "API down: each label of the review is named", d)
    d = env.decide([dict(nowait1, critical="always", critical_volume=0.4)], review(), {"e1": event()}, t0,
                   android_channel="frigate_critical")
    data = d["actions"][0]["data"]["data"]
    check("L4", data["channel"] == "frigate_critical" and data["push"]["sound"]["volume"] == 0.4,
          "critical: chosen Android channel and iOS volume", d)
    d = env.decide([dict(nowait1, critical="always")], review(), {"e1": event()}, t0)
    data = d["actions"][0]["data"]["data"]
    check("L5", data["channel"] == "alarm_stream" and data["push"]["sound"]["volume"] == 1.0 and data["group"] == "frigate-cam_a",
          "defaults: alarm_stream, volume 1.0, one group per camera", d)
    groups = [env.decide([nowait1], review(), {"e1": event()}, t0, notification_group=g)["actions"][0]["data"]["data"]["group"]
              for g in ("rule", "single")]
    check("L6", groups == ["frigate-rule-NoWait", "frigate"], f"groups per rule and single: {groups}")
    # YAML 1.1 reads an unquoted 22:00:00 as 79200 seconds.
    night = rule("Night", objects=["person"], cooldown=0, wait_for_ai=False, start_time=79200, end_time=25200)
    d = env.decide([night], review(), {"e1": event()}, at("2026-12-11 23:00"))
    check("H11", kinds(d) == ["send"], "unquoted hand-written times: 23:00 inside 22:00-07:00", d)
    row("H11", "23:00", "heures écrites sans guillemets (22:00:00 lu en secondes)", d, "plage respectée, envoi")
    d = env.decide([night], review(), {"e1": event()}, at("2026-12-11 12:00"))
    check("H12", d["why"] == ["hours"], "unquoted hand-written times: 12:00 outside", d)
    row("H12", "12:00", "mêmes heures, hors plage", d, "hors heures")
    first_ = rule("First", objects=["person"], cooldown=0, wait_for_ai=False, title="First", critical="never")
    second = rule("Second", objects=["person"], cooldown=0, wait_for_ai=False, title="Second", critical="always")
    d = env.decide([first_, second], review(), {"e1": event()}, t0)
    a = d["actions"][0]["data"]
    check("R2", a["title"] == "First" and a["data"]["push"]["interruption-level"] == "critical",
          "same level: first rule's content; critical from any allowed rule", d)
    row("R2", "-", "deux règles de même niveau", d, "contenu de la première, son critique de la seconde")
    devs = rule("Tablet", devices=[TABLET], objects=["person"], cooldown=0, wait_for_ai=False, days=["mon"])
    d = env.decide([first_, devs], review(), {"e1": event()}, at("2026-12-11 12:00"))
    check("R3", kinds(d) == ["send"] and not kinds(d, TABLET), "per phone: Tablet's only rule is blocked", d)
    row("R3", "vendredi", "Pixel autorisé, Tablet bloqué (lundi)", d, "Pixel seul")
    mixed = review(objects=(("e1", "person"), ("e2", "car")))
    persons = rule("People", objects=["person"], cooldown=0, wait_for_ai=False)
    d = env.decide([persons], mixed, {"e1": event(sub_label="false_positive"), "e2": event("car", desc={
        "description": "Colis", "delivery": True})}, t0, exclusion=True, evaluated={"e1": t0, "e2": t0})
    check("R4", d["why"] == ["rejected"] and not d["actions"], "mixed review: the car is not a person", d)
    row("R4", "-", "revue mixte, personne marquée, voiture prioritaire hors règle", d, "rien")
    two = review(objects=(("e1", "person"), ("e2", "person")))
    d = env.decide([persons], two, {"e1": event(desc={"description": "Colis", "person": False, "delivery": True},
                                                sub_label="false_positive"),
                                    "e2": event(desc={"description": "Passant", "person": True})},
                   t0, exclusion=True, evaluated={"e1": t0, "e2": t0})
    check("R5", d["actions"] and d["actions"][0]["level"] == "normal" and d["actions"][0]["data"]["message"] == "Passant",
          "a marked object passes no priority to another", d)
    row("R5", "-", "objet marqué avec livraison + autre personne", d, "niveau normal")

    # ------------------------------------------------ transitions per phone (#39)
    tr = rule("Main", objects=["person"], cooldown=0, wait_for_ai=False, critical="priority")
    seq = [("description normale", {"description": "Quelqu'un", "person": True}, ["send"]),
           ("hausse de priorité (livraison)", {"description": "Livreur", "delivery": True}, ["ring"]),
           ("même description en double", {"description": "Livreur", "delivery": True}, []),
           ("retour au niveau normal", {"description": "Il repart", "person": True}, ["update"]),
           ("seconde hausse de priorité", {"description": "Il revient", "delivery": True}, ["update"])]
    rv, t = review(), t0
    for i, (what, desc, expected) in enumerate(seq):
        d = env.decide([tr], rv, {"e1": event(desc=desc)}, t + 10 * i)
        check(f"T{i + 1}", kinds(d) == expected, what, d)
        row(f"T{i + 1}", f"{10 * i} s", what, d, " ".join(expected) or "rien")
        rv = apply(rv, d)
    ring = [a for a in env.decide([tr], review(), {"e1": event(desc=seq[1][1])}, t)["actions"]]
    check("T6", ring[0]["data"]["data"]["push"]["interruption-level"] == "critical", "priority is critical by rule")
    rv, t = review(), t0
    no_renotify = dict(tr, renotify_on_priority=False)
    for i, (what, desc, expected) in enumerate(seq[:2]):
        d = env.decide([no_renotify], rv, {"e1": event(desc=desc)}, t + 10 * i)
        rv = apply(rv, d)
    check("T7", kinds(d) == ["update"], "renotify off: the rise is a quiet update", d)
    row("T7", "10 s", "hausse, renotification désactivée", d, "actualisation silencieuse")
    rv = apply(None, env.decide([tr], review(), {"e1": event(desc=seq[0][1])}, t))
    d = env.decide([tr], rv, {"e1": event(desc=seq[3][1])}, t + 10, silent=False)
    check("T8", kinds(d) == [], "quiet updates off: no ordinary update", d)
    d = env.decide([tr], rv, {"e1": event(desc=seq[1][1])}, t + 10, silent=False)
    check("T9", kinds(d) == ["ring"], "quiet updates off: the rise still rings", d)
    d = env.decide([tr], rv, {"e1": event(desc=seq[3][1])}, t + 1)
    check("T10", kinds(d) == [] and d["timer"] == t + 2, "update within 2 s: postponed by the timer", d)
    row("T10", "1 s", "changement à moins de 2 s", d, "reporté à 2 s")
    # Withdrawal, per phone and only with the exclusion.
    rv = apply(None, env.decide([persons], two, {"e1": event(desc=p), "e2": event(desc=p)}, t0, exclusion=True,
                                evaluated={"e1": t0, "e2": t0}))
    d = env.decide([persons], rv, {"e1": event(sub_label="false_positive"), "e2": event(desc=p)}, t0 + 60,
                   exclusion=True, evaluated={"e1": t0, "e2": t0})
    check("X1", "withdraw" not in kinds(d), "one person of two marked: kept", d)
    row("X1", "60 s", "correction tardive, une personne sur deux marquée", d, "conservée")
    d = env.decide([persons], rv, {"e1": event(sub_label="false_positive"), "e2": event(sub_label="false_positive")},
                   t0 + 90, exclusion=True, evaluated={"e1": t0, "e2": t0})
    check("X2", kinds(d) == ["withdraw"], "all marked: withdrawn", d)
    row("X2", "90 s", "les deux personnes marquées", d, "retrait")
    d = env.decide([persons], rv, {"e1": event(sub_label="false_positive")}, t0 + 90, exclusion=True,
                   evaluated={"e1": t0, "e2": t0})
    check("X3", "withdraw" not in kinds(d), "incomplete API answer: never a withdrawal", d)
    row("X3", "90 s", "réponse API incomplète", d, "conservée")
    keep = rule("Cars", objects=["car"], cooldown=0, wait_for_ai=False, days=["mon"])
    three = review(objects=(("e1", "person"), ("e2", "person"), ("e3", "car")))
    rv3 = apply(None, env.decide([persons, keep], three, {"e1": event(desc=p), "e2": event(desc=p), "e3": event("car")},
                                 t0, exclusion=True, evaluated={"e1": t0, "e2": t0, "e3": t0}))
    d = env.decide([persons, keep], rv3, {"e1": event(sub_label="false_positive"), "e2": event(sub_label="false_positive"),
                                          "e3": event("car")}, at("2026-12-11 12:00"), exclusion=True,
                   evaluated={"e1": t0, "e2": t0, "e3": t0})
    check("X4", kinds(d) == [] and d["why"] == ["rejected", "hours"],
          "another rule of the phone (car, outside its hours) keeps it", d)
    row("X4", "vendredi", "personnes toutes marquées, voiture d'une autre règle hors horaires", d, "conservée")
    rv_std = apply(None, env.decide([persons], two, {"e1": event(desc=p), "e2": event(desc=p)}, t0))
    d = env.decide([persons], rv_std, {"e1": event(sub_label="false_positive"), "e2": event(sub_label="false_positive")},
                   t0 + 90)
    check("X5", "withdraw" not in kinds(d), "standalone mode never withdraws", d)
    row("X5", "90 s", "mode autonome, tout marqué", d, "conservée")

    # ------------------------------------------------ #26 shared dataset
    contract = json.load(open(f"{REPO}/tests/fixtures/contract-26.json"))
    case_rule = rule("Contract", objects=["person"], cooldown=0, priority_fields=contract["bp2_config"]["priority_fields"])
    for spaced in (False, True):
        for n, c in enumerate(contract["bp2_cases"]["rows"]):
            raw = c.get("raw") or json.dumps(c["answer"], ensure_ascii=False, indent=2 if spaced else None).strip()
            exclusion = c.get("exclude_marked", contract["bp2_config"]["exclude_marked"])
            d = env.decide([case_rule], review(), {"e1": event(desc=raw, sub_label=c["sub_label"])}, t0,
                           exclusion=exclusion, evaluated={"e1": t0})
            exp = c["expect"]
            if "skipped" in exp:
                ok = not d["actions"]
            else:
                level = "priority" if "priority level" in exp else "normal"
                ok = kinds(d) == ["send"] and d["actions"][0]["level"] == level
                if "text shown" in exp:
                    ok = ok and d["actions"][0]["data"]["message"] == c["raw"]
            variant = "spaced" if spaced else "compact"
            check(f"C{n + 1}-{variant}", ok, exp, d)
            if not spaced:
                marked = ", objet marqué" if c["sub_label"] else ""
                row(f"C{n + 1}", "-", f"#26 cas {n + 1} ({'filtre' if exclusion else 'autonome'}{marked}) : `{raw}`", d,
                    EXPECT_FR.get(exp, exp))
    for n, raw in enumerate(contract["structure_cases"]["raw"]):
        d = env.decide([case_rule], review(t0=t0), {"e1": event(desc=raw)}, t0 + 8)
        want = contract["structure_cases"]["bp2_text"][n]
        want = "person" if want == "classic alert text" else want
        check(f"S{n + 1}", kinds(d) == ["send"] and d["actions"][0]["level"] == "normal"
              and d["actions"][0]["data"]["message"] == want, f"structure {n + 1}: {want!r}", d)

    with open(f"{OUT}/decisions.md", "w") as f:
        f.write("| Cas | Heure | Situation | Envois (téléphone, type, niveau) | Statut des règles | Attendu |\n")
        rows = sorted(ROWS, key=lambda r: (GROUPS.index(r[2]), int(r[3:r.index(" ", 3)])))
        f.write("|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")
    print(f"\n{len(FAILED)} failed", *FAILED, sep="\n")
    await hass.async_stop(force=True)
    sys.exit(1 if FAILED else 0)


asyncio.run(main())
