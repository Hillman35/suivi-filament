from app.db import DB
from app.stages import NAMES, SWAPS
from app.tracker import Tracker

PLAN = [2, 13, 1, 14, 4, 1, 77]


def printing(tmp_path, **more):
    t = Tracker(DB(str(tmp_path / "t.db")), str(tmp_path))
    t.handle({"command": "push_status", "gcode_state": "RUNNING", "subtask_name": "Vase", "subtask_id": "7", "gcode_file": "Vase.3mf",
              "layer_num": 0, "total_layer_num": 240, **more})
    return t


def seen(t):
    return t.view()["stage"]


def test_preparation_steps(tmp_path):
    t = printing(tmp_path, stg=PLAN, stg_cur=2)
    assert (seen(t)["now"], seen(t)["at"], len(seen(t)["plan"])) == ("Chauffe du plateau", 0, 7)
    where = []
    for n in (13, 1, 14, 4, 1):
        t.handle({"stg_cur": n})
        where.append(seen(t)["at"])
    assert where == [1, 2, 3, 4, 5]                 # le second nivellement ne ramène pas au premier
    t.handle({"stg_cur": 0, "layer_num": 1})
    assert seen(t) == {"now": "Impression", "layer": 1, "layers": 240, "plan": [], "at": None}


def test_filament_change_says_purge(tmp_path):
    t = printing(tmp_path, stg=PLAN, stg_cur=0, layer_num=12)
    t.handle({"stg_cur": 4, "ams_status": 0x103})
    assert seen(t)["now"] == "Coupe du filament" and seen(t)["plan"] == []      # en cours d'impression, plus de liste
    t.handle({"ams_status": 0x107})
    assert seen(t)["now"] == "Purge de l'ancien filament" and seen(t)["layer"] == 12
    t.handle({"ams_status": 0x109})
    assert seen(t)["now"] == "Changement de filament"
    t.handle({"stg_cur": 0, "ams_status": 0x300})
    assert seen(t)["now"] == "Impression"
    t.handle({"stg_cur": 1, "ams_status": 0x107})
    assert seen(t)["now"] == NAMES[1]


def test_pause_reason_then_nothing_once_over(tmp_path):
    t = printing(tmp_path, stg_cur=0, layer_num=3)
    t.handle({"gcode_state": "PAUSE", "stg_cur": 6})
    assert seen(t)["now"] == "Pause : plus de filament"
    t.handle({"gcode_state": "FAILED"})
    assert seen(t) is None


def test_unknown_or_missing_values(tmp_path):
    t = printing(tmp_path)
    assert seen(t)["now"] == ""
    for bad in ({"stg_cur": 255}, {"stg_cur": 999}, {"stg_cur": "x", "stg": None, "ams_status": None}, {"stg": ["a", 999, 1]}):
        t.handle(bad)
        assert (seen(t)["now"], seen(t)["plan"]) == ("", [])


def test_every_step_has_a_name():
    assert sorted(NAMES) == list(range(78)) and all(NAMES.values()) and all(SWAPS.values())
