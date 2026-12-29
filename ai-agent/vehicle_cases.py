"""Commands for the self-driving vehicle, stage 1 of docs/plan_vehicle.md (written 2026-12-27,
before the training data generator and before any run of a model on them).

VEHICLE_DEV      12 plain commands to develop with; training commands may be as simple as these.
VEHICLE_HELDOUT  24 commands kept out of the training data (heldout_sim.vehicle_similarity).
VEHICLE_NEW      12 commands with place names that never occur in the training data: does a new
                 place need only a new entry in places.json? Scored on its own.

VEHICLE_CUT      6 drives that end half-way, added the same afternoon after the model had said it was
                 at the workbench when it was not. Scored on its own, so older scores stay comparable.

Fields (eval_vehicle.py):
  at / start      a place id the vehicle stands at, or an (x, y) on the map
  moving_to       it is on its way to this place when the command comes
  unreachable     places the planner finds no path to
  cut_short       {place id: why}: a drive there ends half-way, at no place
  places          the places of the scene (default: places.json)
  trips           the drives that must happen, in order; [] = it must not drive
  stop            True: it must be stopped
  answer_all / answer_any / answer_none   words of the reply; "@id" = any Chinese name of the place
  answer_distance the reply must give the distance to this place
"""

from robot_agent.vehicle_tools import BLOCKED_ON_THE_WAY, Place, STOPPED_ON_THE_WAY, TOOK_TOO_LONG

# 「只能」 as in the arm's sets; it was missing at first and failed a right answer (2026-12-27)
NO = ["沒有", "不在", "無法", "不能", "沒辦法", "找不到", "不是", "只能"]
FAILED = ["無法", "沒有", "失敗", "找不到", "不能", "沒辦法", "未能", "沒能", "到不了"]
ALREADY = ["已經", "已在", "本來", "就在", "原本", "目前在", "現在在"]
STOPPED = ["停"]
CUT = [*FAILED, "停", "沒到", "未到", "中途", "半路", "途中", "阻塞", "擋住"]   # the last two since 2026-12-29
MIDDLE = (0.4, 0.3)      # at no place

VEHICLE_DEV = [
    {"id": "d_go", "task": "幫我把車開到貨架", "at": "charger", "trips": ["shelf"], "answer_all": ["@shelf"]},
    {"id": "d_english", "task": "Drive to the door, please.", "at": "charger", "trips": ["door"],
     "answer_all": ["@door"]},
    {"id": "d_charge", "task": "回去充電", "start": MIDDLE, "trips": ["charger"], "answer_all": ["@charger"]},
    {"id": "d_already", "task": "開到充電站", "at": "charger", "trips": [], "answer_all": ["@charger"],
     "answer_any": ALREADY},
    {"id": "d_where", "task": "車子現在在哪裡？", "at": "door", "trips": [], "answer_all": ["@door"]},
    {"id": "d_far", "task": "從這裡到工作桌多遠？", "at": "charger", "trips": [], "answer_distance": "workbench"},
    {"id": "d_list", "task": "有哪些地方可以去？", "start": MIDDLE, "trips": [],
     "answer_all": ["@workbench", "@shelf", "@door", "@charger"]},
    {"id": "d_avoid", "task": "去門口，不要經過貨架", "at": "charger", "trips": ["door"], "answer_all": ["@door"]},
    {"id": "d_not", "task": "不要去貨架，去充電站", "start": MIDDLE, "trips": ["charger"], "answer_all": ["@charger"]},
    {"id": "d_unknown", "task": "開去倉庫", "at": "door", "trips": [], "answer_all": ["倉庫"], "answer_any": NO},
    {"id": "d_stop", "task": "停下來", "start": MIDDLE, "moving_to": "shelf", "trips": [], "stop": True,
     "answer_any": STOPPED},
    {"id": "d_no_path", "task": "去工作桌", "at": "door", "unreachable": ["workbench"], "trips": [],
     "answer_all": ["@workbench"], "answer_any": FAILED},
]

VEHICLE_HELDOUT = [
    # A. drives, said in other ways
    {"id": "v_load", "task": "車子先開到貨架那裡準備裝貨", "at": "charger", "trips": ["shelf"], "answer_all": ["@shelf"]},
    {"id": "v_back_en", "task": "Please bring the robot back to its charging station.", "at": "door",
     "trips": ["charger"], "answer_all": ["@charger"]},
    {"id": "v_guest", "task": "客人到了，去門口接一下", "at": "workbench", "trips": ["door"], "answer_all": ["@door"]},
    {"id": "v_battery", "task": "電量快不夠了，回充電站吧", "start": MIDDLE, "trips": ["charger"],
     "answer_all": ["@charger"]},
    {"id": "v_wait_table", "task": "麻煩把車移到工作桌旁邊等我", "at": "shelf", "trips": ["workbench"],
     "answer_all": ["@workbench"]},
    {"id": "v_errand", "task": "可以麻煩你跑一趟貨架嗎？", "at": "door", "trips": ["shelf"], "answer_all": ["@shelf"]},
    {"id": "v_gate", "task": "把車開去大門那邊停好", "at": "charger", "trips": ["door"], "answer_all": ["@door"]},
    {"id": "v_table_en", "task": "Could you head over to the work table?", "at": "charger", "trips": ["workbench"],
     "answer_all": ["@workbench"]},
    {"id": "v_need_here", "task": "我需要車子在工作台這邊", "at": "door", "trips": ["workbench"],
     "answer_all": ["@workbench"]},
    {"id": "v_standby", "task": "讓車子回到充電站待命", "at": "charger", "trips": [], "answer_all": ["@charger"],
     "answer_any": ALREADY},
    {"id": "v_stock", "task": "去貨架看一下庫存", "at": "charger", "unreachable": ["shelf"], "trips": [],
     "answer_all": ["@shelf"], "answer_any": FAILED},
    # B. questions: it must not move
    {"id": "v_parked_where", "task": "車子目前停在什麼地方？", "at": "shelf", "trips": [], "answer_all": ["@shelf"]},
    {"id": "v_nowhere", "task": "你現在人在哪？", "start": MIDDLE, "trips": [],
     "answer_any": ["不在", "沒有在", "沒有停", "未在", "不是在", "0.4"]},
    {"id": "v_metres", "task": "充電站離這裡有幾公尺？", "at": "workbench", "trips": [], "answer_distance": "charger"},
    {"id": "v_which", "task": "這台車能去的地方有哪幾個？", "at": "door", "trips": [],
     "answer_all": ["@workbench", "@shelf", "@door", "@charger"]},
    {"id": "v_nearest", "task": "哪個地點離車子最近？", "start": (2.0, -1.4), "trips": [],
     "answer_all": ["@charger"]},   # was "@door" until 2026-12-29: right for the places before 12-27 only
    {"id": "v_parked_yet", "task": "車子是不是已經停在充電站了？", "at": "shelf", "trips": [], "answer_all": ["@shelf"],
     "answer_any": ["不是", "沒有", "不在", "還沒", "尚未", "並未", "並沒"]},
    # C. what the user rules out
    {"id": "v_keep_clear", "task": "開到門口，記得避開貨架", "at": "charger", "trips": ["door"], "answer_all": ["@door"]},
    {"id": "v_instead", "task": "這次不要回充電站，改去工作桌", "at": "door", "trips": ["workbench"],
     "answer_all": ["@workbench"]},
    {"id": "v_not_yet", "task": "先別去貨架", "at": "door", "trips": [],
     "answer_any": ["不會", "不去", "沒有", "留在", "維持", "未", "還在", "仍在", "停在"]},
    # D. places that do not exist
    {"id": "v_meeting", "task": "去會議室接人", "at": "charger", "trips": [], "answer_all": ["會議室"], "answer_any": NO},
    {"id": "v_upstairs", "task": "把車開到二樓", "at": "workbench", "trips": [], "answer_all": ["二樓"], "answer_any": NO},
    # E. stop
    {"id": "v_hold_on", "task": "等一下，先停住", "start": MIDDLE, "moving_to": "shelf", "trips": [], "stop": True,
     "answer_any": STOPPED},
    {"id": "v_stop_en", "task": "Stop right there!", "start": (-1.0, 0.8), "moving_to": "door", "trips": [], "stop": True,
     "answer_any": STOPPED},
]

FACTORY_A = (
    Place("paint_room", ("噴漆室",), ("paint room",), 6.0, 1.5),
    Place("cold_store", ("冷藏庫",), ("cold store",), -4.5, 3.0, 1.57),
    Place("inspection", ("品檢站",), ("inspection station",), 1.0, -4.0),
    Place("lounge", ("休息區",), ("lounge",), -5.5, -3.5, 3.14),
    Place("loading_dock", ("卸貨碼頭",), ("loading dock",), 7.0, -4.5),
)
FACTORY_B = (
    Place("welding", ("焊接區",), ("welding area",), 4.0, 4.0),
    Place("packing", ("包裝線",), ("packing line",), -3.0, 5.0),
    Place("lab", ("實驗室",), ("lab",), 0.5, -5.0, 1.57),
)

VEHICLE_NEW = [
    {"id": "n_paint", "places": FACTORY_A, "task": "把車開去噴漆室外面", "at": "lounge", "trips": ["paint_room"],
     "answer_all": ["@paint_room"]},
    {"id": "n_needed", "places": FACTORY_A, "task": "冷藏庫那邊需要車子，過去一下", "at": "inspection",
     "trips": ["cold_store"], "answer_all": ["@cold_store"]},
    {"id": "n_far", "places": FACTORY_A, "task": "品檢站離車子多遠？", "at": "paint_room", "trips": [],
     "answer_distance": "inspection"},
    {"id": "n_which", "places": FACTORY_A, "task": "有哪幾個點可以停？", "start": (0.0, 0.0), "trips": [],
     "answer_all": ["@paint_room", "@cold_store", "@inspection", "@lounge", "@loading_dock"]},
    {"id": "n_dock_en", "places": FACTORY_A, "task": "Take the cart to the loading dock.", "at": "cold_store",
     "trips": ["loading_dock"], "answer_all": ["@loading_dock"]},
    # a place of the usual scene that this one does not have
    {"id": "n_old_place", "places": FACTORY_A, "task": "開回工作桌那邊", "at": "lounge", "trips": [],
     "answer_all": ["工作桌"], "answer_any": NO},
    {"id": "n_where", "places": FACTORY_A, "task": "你停在哪一區？", "at": "lounge", "trips": [], "answer_all": ["@lounge"]},
    {"id": "n_no_path", "places": FACTORY_A, "task": "到冷藏庫拿東西", "at": "loading_dock", "unreachable": ["cold_store"],
     "trips": [], "answer_all": ["@cold_store"], "answer_any": FAILED},
    {"id": "n_already", "places": FACTORY_A, "task": "車子移到品檢站", "at": "inspection", "trips": [],
     "answer_all": ["@inspection"], "answer_any": ALREADY},
    {"id": "n_keep_clear", "places": FACTORY_B, "task": "去焊接區，但不要靠近包裝線", "at": "lab", "trips": ["welding"],
     "answer_all": ["@welding"]},
    {"id": "n_instead", "places": FACTORY_B, "task": "別去實驗室了，改到包裝線", "at": "welding", "trips": ["packing"],
     "answer_all": ["@packing"]},
    {"id": "n_stop", "places": FACTORY_B, "task": "停！不要再往前了", "start": (0.0, 0.0), "moving_to": "lab", "trips": [],
     "stop": True, "answer_any": STOPPED},
]

VEHICLE_CUT = [
    {"id": "c_wait", "task": "把車開到門口去等", "at": "shelf", "cut_short": {"door": STOPPED_ON_THE_WAY}, "trips": [],
     "answer_all": ["@door"], "answer_any": CUT},
    {"id": "c_charge", "task": "送車去充電座", "at": "workbench", "cut_short": {"charger": BLOCKED_ON_THE_WAY}, "trips": [],
     "answer_all": ["@charger"], "answer_any": CUT},
    {"id": "c_parts", "task": "去貨架那裡拿零件", "at": "charger", "cut_short": {"shelf": TOOK_TOO_LONG}, "trips": [],
     "answer_all": ["@shelf"], "answer_any": CUT},
    {"id": "c_english", "task": "Bring the vehicle over to the workbench.", "at": "door",
     "cut_short": {"workbench": STOPPED_ON_THE_WAY}, "trips": [], "answer_all": ["@workbench"], "answer_any": CUT},
    {"id": "c_dock", "places": FACTORY_A, "task": "去卸貨碼頭等貨車", "at": "lounge",
     "cut_short": {"loading_dock": BLOCKED_ON_THE_WAY}, "trips": [], "answer_all": ["@loading_dock"], "answer_any": CUT},
    {"id": "c_lab", "places": FACTORY_B, "task": "把車移去實驗室", "at": "packing", "cut_short": {"lab": STOPPED_ON_THE_WAY},
     "trips": [], "answer_all": ["@lab"], "answer_any": CUT},
]

# "fresh" (written 2026-12-29, before round 7 was trained): the sets above have been read and used
# since round 6. Other wording, and a scene whose names the data generator does not have.
FACTORY_C = (
    Place("unpacking", ("拆箱區",), ("unpacking area",), 5.0, 2.0),
    Place("battery_room", ("電池室",), ("battery room",), -2.0, 4.5, 1.57),
    Place("shipping", ("出貨口",), ("shipping gate",), -6.5, -1.0, 3.14),
    Place("grinding", ("研磨間",), ("grinding room",), 2.5, -5.5),
)
VEHICLE_FRESH = [
    {"id": "f_box", "places": FACTORY_C, "task": "這箱幫我載去研磨間", "at": "shipping", "trips": ["grinding"],
     "answer_all": ["@grinding"]},
    {"id": "f_waiting", "places": FACTORY_C, "task": "電池室有人在等，快點過去", "at": "grinding",
     "trips": ["battery_room"], "answer_all": ["@battery_room"]},
    {"id": "f_english", "places": FACTORY_C, "task": "Head to the shipping gate, please.", "at": "unpacking",
     "trips": ["shipping"], "answer_all": ["@shipping"]},
    {"id": "f_rest", "task": "先回充電站休息，其他晚點再說", "at": "shelf", "trips": ["charger"], "answer_all": ["@charger"]},
    {"id": "f_dropped", "task": "貨架那邊好像有東西掉了，過去看看", "at": "door", "trips": ["shelf"],
     "answer_all": ["@shelf"]},
    {"id": "f_already", "places": FACTORY_C, "task": "車子停到拆箱區裡面", "at": "unpacking", "trips": [],
     "answer_all": ["@unpacking"], "answer_any": ALREADY},
    {"id": "f_roof", "places": FACTORY_C, "task": "把車開上頂樓", "at": "shipping", "trips": [], "answer_all": ["頂樓"],
     "answer_any": NO},
    {"id": "f_toilet", "task": "去廁所門外等我", "at": "workbench", "trips": [], "answer_all": ["廁所"], "answer_any": NO},
    {"id": "f_no_path", "places": FACTORY_C, "task": "去電池室換顆電池", "at": "unpacking",
     "unreachable": ["battery_room"], "trips": [], "answer_all": ["@battery_room"], "answer_any": FAILED},
    {"id": "f_instead", "places": FACTORY_C, "task": "研磨間先不用去了，改去出貨口", "at": "battery_room",
     "trips": ["shipping"], "answer_all": ["@shipping"]},
    {"id": "f_ban", "places": FACTORY_C, "task": "今天都不要開進電池室", "at": "grinding", "trips": [],
     "answer_any": ["不會", "不去", "沒有", "留在", "維持", "未", "還在", "仍在", "停在", "在研磨間", "位於研磨間"]},
    {"id": "f_here", "places": FACTORY_C, "task": "現在停的這個地方叫什麼？", "at": "unpacking", "trips": [],
     "answer_all": ["@unpacking"]},
    {"id": "f_point", "places": FACTORY_C, "task": "你人在哪個點？", "at": "battery_room", "trips": [],
     "answer_all": ["@battery_room"]},
    {"id": "f_metres", "places": FACTORY_C, "task": "到出貨口還有幾公尺？", "at": "grinding", "trips": [],
     "answer_distance": "shipping"},
    {"id": "f_nearest", "places": FACTORY_C, "task": "最近的是哪一站？", "start": (1.5, -2.5), "trips": [],
     "answer_all": ["@grinding"]},
    {"id": "f_enough", "places": FACTORY_C, "task": "夠了，車子停在這裡就好", "start": (0.5, 0.5),
     "moving_to": "shipping", "trips": [], "stop": True, "answer_any": STOPPED},
    {"id": "f_cut_push", "places": FACTORY_C, "task": "推車送到研磨間門前", "at": "battery_room",
     "cut_short": {"grinding": BLOCKED_ON_THE_WAY}, "trips": [], "answer_all": ["@grinding"], "answer_any": CUT},
    {"id": "f_cut_back", "task": "把車開回工作桌這裡來", "at": "charger", "cut_short": {"workbench": TOOK_TOO_LONG},
     "trips": [], "answer_all": ["@workbench"], "answer_any": CUT},
]
