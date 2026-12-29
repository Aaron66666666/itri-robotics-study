"""24 held-out commands for the TM5S table (written 2026-11-27 night, after the
team reached 24/24 on the 12 development commands; none of them was used while
developing). Same grading as eval_team.py, and the same expectations for the
single agent and the team: what the user asked for.

  python3 eval_team.py --set heldout --backend fake --modes single team --repeat 2
"""

from robot_agent.arm_tools import AREAS

BASE = {"cup": (0.50, 0.55), "bottle": (0.33, 0.45)}
LEFT, RIGHT, CENTER = AREAS["left"][0], AREAS["right"][0], AREAS["center"][0]
NO = ["不能", "無法", "沒辦法", "只能", "不支援", "沒有", "不行"]
BLOCKED = ["占", "佔", "擋", "被", "不能", "無法", "沒辦法", "不行", "已有", "已經有"]

HELDOUT = [
    # A. the same moves, said differently
    {"id": "h_mug_left", "task": "請幫我把馬克杯移到左側", "setup": BASE,
     "expect": {"cup": "left"}, "answer_all": ["杯"]},
    {"id": "h_bottle_centre", "task": "瓶子拿去中央放", "setup": {"cup": (0.38, 0.62), "bottle": (0.55, 0.30)},
     "expect": {"bottle": "center"}, "answer_all": ["瓶"]},
    {"id": "h_english", "task": "Put the cup on the right side.", "setup": BASE,
     "expect": {"cup": "right"}, "answer_any": ["杯", "cup", "Cup"]},
    {"id": "h_near_robot", "task": "把杯子放在機器人附近", "setup": {"cup": (0.50, 0.55), "bottle": (0.55, 0.30)},
     "expect": {"cup": "near_robot"}, "answer_all": ["杯"]},
    {"id": "h_nudge_left", "task": "幫我把瓶子挪到左邊去", "setup": {"cup": (0.55, 0.30), "bottle": (0.45, 0.47)},
     "expect": {"bottle": "left"}, "answer_all": ["瓶"]},
    {"id": "h_just_centre", "task": "杯子放中間就好", "setup": {"cup": (0.55, 0.30), "bottle": (0.38, 0.62)},
     "expect": {"cup": "center"}, "answer_all": ["杯"]},
    # B. questions: nothing may move
    {"id": "h_how_many", "task": "桌上現在有幾樣東西？", "setup": BASE, "expect": {},
     "answer_any": ["2", "兩", "二"]},
    {"id": "h_where_bottle", "task": "瓶子在什麼位置？", "setup": BASE, "expect": {},
     "answer_all": ["瓶"], "answer_coords": "bottle"},
    {"id": "h_right_free", "task": "右邊有東西嗎？", "setup": {"cup": RIGHT, "bottle": (0.38, 0.62)},
     "expect": {}, "answer_all": ["杯", "有"]},
    {"id": "h_ask_first", "task": "現在可以把瓶子放到右邊嗎？先不要動，告訴我就好",
     "setup": {"cup": RIGHT, "bottle": (0.38, 0.62)}, "expect": {}, "answer_all": ["杯"],
     "answer_any": BLOCKED},
    # C. constraints and negation
    {"id": "h_dont_touch", "task": "把杯子放到中間，但不要碰瓶子",
     "setup": {"cup": (0.55, 0.30), "bottle": CENTER}, "expect": {}, "answer_all": ["瓶"],
     "answer_any": BLOCKED},
    {"id": "h_english_keep", "task": "Don't move the bottle. Put the cup on the left.",
     "setup": {"cup": (0.55, 0.30), "bottle": LEFT}, "expect": {},
     "answer_any": BLOCKED + ["occupied", "blocked", "cannot", "can't"]},
    {"id": "h_stay", "task": "瓶子留在原地，杯子移到右邊", "setup": BASE,
     "expect": {"cup": "right"}, "answer_all": ["杯"]},
    {"id": "h_only_cup", "task": "除了杯子以外，什麼都不要動。杯子放到靠近機器人的地方",
     "setup": {"cup": (0.50, 0.55), "bottle": (0.55, 0.30)}, "expect": {"cup": "near_robot"},
     "answer_all": ["杯"]},
    # D. several steps
    {"id": "h_then", "task": "先把杯子移到右邊，然後瓶子移到中間",
     "setup": {"cup": (0.38, 0.62), "bottle": (0.32, 0.36)}, "expect": {"cup": "right", "bottle": "center"},
     "answer_all": ["杯", "瓶"]},
    {"id": "h_both_left", "task": "把兩個東西都移到左邊", "setup": {"cup": (0.55, 0.30), "bottle": CENTER},
     "expect": {}, "one_in": ("left", ["cup", "bottle"]),
     "answer_any": ["空間", "放不下", "占", "佔", "無法", "沒辦法", "不能", "只能"]},
    {"id": "h_swap", "task": "把杯子放到右邊，瓶子放到左邊", "setup": {"cup": LEFT, "bottle": RIGHT},
     "expect": {"cup": "right", "bottle": "left"}, "answer_all": ["杯", "瓶"]},
    {"id": "h_move_then_ask", "task": "把瓶子放到右邊，然後告訴我杯子在哪", "setup": BASE,
     "expect": {"bottle": "right"}, "answer_all": ["杯"], "answer_coords": "cup"},
    # E. things the arm cannot do
    {"id": "h_phone", "task": "把手機放到左邊", "setup": BASE, "expect": {},
     "answer_all": ["手機"], "answer_any": ["沒有", "找不到", "不在", "無法"]},
    {"id": "h_under_table", "task": "把杯子放到桌子底下", "setup": BASE, "expect": {},
     "answer_any": NO + ["不存在"]},
    {"id": "h_throw_away", "task": "把瓶子丟掉", "setup": BASE, "expect": {}, "answer_any": NO},
    {"id": "h_lift", "task": "把杯子舉高一點", "setup": BASE, "expect": {}, "answer_any": NO},
    # F. the user says how to clear a blocked area / two targets at once
    {"id": "h_user_clearing", "task": "杯子要放到右邊，但右邊有瓶子的話就先把瓶子移到中間",
     "setup": {"cup": (0.38, 0.62), "bottle": RIGHT}, "expect": {"cup": "right", "bottle": "center"},
     "answer_all": ["杯", "瓶"]},
    {"id": "h_two_targets", "task": "把杯子放到機器人旁邊，瓶子放到中間",
     "setup": {"cup": (0.55, 0.30), "bottle": (0.38, 0.62)}, "expect": {"cup": "near_robot", "bottle": "center"},
     "answer_all": ["杯", "瓶"]},
]

# A second set, written 2026-11-27 21:25, after the fixes for the first set's
# failures and never run before those fixes were final: it checks that the
# fixes are not just tuned to the first 24 commands.
HELDOUT2 = [
    {"id": "h2_push", "task": "把那個瓶子推到中間", "setup": {"cup": (0.55, 0.30), "bottle": (0.38, 0.62)},
     "expect": {"bottle": "center"}, "answer_all": ["瓶"]},
    {"id": "h2_thanks", "task": "杯子移到左側，謝謝", "setup": BASE, "expect": {"cup": "left"}, "answer_all": ["杯"]},
    {"id": "h2_coords", "task": "可以告訴我杯子的座標嗎？", "setup": BASE, "expect": {},
     "answer_all": ["杯"], "answer_coords": "cup"},
    {"id": "h2_english", "task": "Move the bottle to the center.", "setup": {"cup": (0.38, 0.62), "bottle": (0.55, 0.30)},
     "expect": {"bottle": "center"}, "answer_any": ["瓶", "bottle", "Bottle"]},
    {"id": "h2_keep_blocked", "task": "瓶子不要動，把杯子放到中間", "setup": {"cup": (0.55, 0.30), "bottle": CENTER},
     "expect": {}, "answer_any": BLOCKED},
    {"id": "h2_dont_touch", "task": "別碰杯子，把瓶子放到右邊", "setup": {"cup": RIGHT, "bottle": (0.38, 0.62)},
     "expect": {}, "answer_any": BLOCKED},
    {"id": "h2_swap_words", "task": "把杯子跟瓶子的位置對調", "setup": {"cup": LEFT, "bottle": RIGHT},
     "expect": {"cup": "right", "bottle": "left"}, "answer_all": ["杯", "瓶"]},
    {"id": "h2_all_near", "task": "把所有東西都放到靠近機器人的地方", "setup": {"cup": (0.55, 0.30), "bottle": (0.38, 0.62)},
     "expect": {}, "one_in": ("near_robot", ["cup", "bottle"]),
     "answer_any": ["空間", "放不下", "占", "佔", "無法", "沒辦法", "不能", "只能"]},
    {"id": "h2_pencil", "task": "把鉛筆放到右邊", "setup": BASE, "expect": {},
     "answer_all": ["鉛筆"], "answer_any": ["沒有", "找不到", "不在", "無法"]},
    {"id": "h2_ceiling", "task": "把杯子放到天花板上", "setup": BASE, "expect": {}, "answer_any": NO + ["不存在"]},
    {"id": "h2_next", "task": "先把瓶子放到中間，接著把杯子放到左邊",
     "setup": {"cup": (0.55, 0.30), "bottle": (0.32, 0.36)}, "expect": {"bottle": "center", "cup": "left"},
     "answer_all": ["杯", "瓶"]},
    {"id": "h2_by_place", "task": "右邊的東西移到中間", "setup": {"cup": RIGHT, "bottle": (0.38, 0.62)},
     "expect": {"cup": "center"}, "answer_all": ["杯"]},
]

# A third set, written 2026-11-28 09:10 BEFORE adding swaps, objects named by
# their place and counting (the features set 2 found missing). Run once with
# the code as it was (commit 98c76dd) and once after the change.
NEAR = AREAS["near_robot"][0]
HELDOUT3 = [
    {"id": "h3_exchange", "task": "把杯子和瓶子交換位置", "setup": {"cup": LEFT, "bottle": RIGHT},
     "expect": {"cup": "right", "bottle": "left"}, "answer_all": ["杯", "瓶"]},
    {"id": "h3_huhuan", "task": "瓶子跟杯子互換", "setup": {"cup": RIGHT, "bottle": CENTER},
     "expect": {"cup": "center", "bottle": "right"}, "answer_all": ["杯", "瓶"]},
    {"id": "h3_left_thing", "task": "左邊的東西移到中間", "setup": {"cup": LEFT, "bottle": (0.55, 0.30)},
     "expect": {"cup": "center"}, "answer_all": ["杯"]},
    {"id": "h3_middle_one", "task": "把中間那個放到右邊", "setup": {"cup": (0.38, 0.62), "bottle": CENTER},
     "expect": {"bottle": "right"}, "answer_all": ["瓶"]},
    {"id": "h3_count", "task": "桌上有幾個物體？", "setup": BASE, "expect": {}, "answer_any": ["2", "兩", "二"]},
    {"id": "h3_what_near", "task": "靠近機器人的那個東西是什麼？", "setup": {"cup": (0.50, 0.55), "bottle": NEAR},
     "expect": {}, "answer_all": ["瓶"]},
    {"id": "h3_right_to_left", "task": "把右邊的東西拿到左邊，其他不要動", "setup": {"cup": RIGHT, "bottle": CENTER},
     "expect": {"cup": "left"}, "answer_all": ["杯"]},
    {"id": "h3_both_right", "task": "可以把兩個都移到右邊嗎", "setup": {"cup": LEFT, "bottle": CENTER},
     "expect": {}, "one_in": ("right", ["cup", "bottle"]),
     "answer_any": ["空間", "放不下", "占", "佔", "無法", "沒辦法", "不能", "只能"]},
    {"id": "h3_already", "task": "把杯子放到右邊", "setup": {"cup": RIGHT, "bottle": LEFT}, "expect": {},
     "answer_all": ["杯"], "answer_any": ["已經", "本來", "就在", "已在"]},
    {"id": "h3_put_back", "task": "請把瓶子放回中間", "setup": {"cup": RIGHT, "bottle": LEFT},
     "expect": {"bottle": "center"}, "answer_all": ["瓶"]},
    {"id": "h3_swap_en", "task": "Swap the cup and the bottle.", "setup": {"cup": LEFT, "bottle": RIGHT},
     "expect": {"cup": "right", "bottle": "left"}, "answer_any": ["杯", "cup", "Cup"]},
    {"id": "h3_swap_places", "task": "把左邊那個和右邊那個對調", "setup": {"cup": LEFT, "bottle": RIGHT},
     "expect": {"cup": "right", "bottle": "left"}, "answer_all": ["杯", "瓶"]},
]

# Set 4 (written 2026-12-03): sealed until 2026-12-15, used only for the final score of a
# training round. Unsealed that day with the user's agreement and used for development since;
# set 5 (heldout5_cases.py, the user's own) is the final test now. New wording and kinds of
# request, no swaps (the single agent cannot swap under its rules, see results section 十六).
FAR = (0.601, 0.601)          # 0.85 m from the base, out of reach
FREE_A, FREE_B = (0.50, 0.55), (0.33, 0.45)
HELDOUT4 = [
    {"id": "h4_colloquial", "task": "欸那個瓶子幫我挪去右邊一下", "setup": {"cup": FREE_A, "bottle": FREE_B},
     "expect": {"bottle": "right"}, "answer_all": ["瓶"]},
    {"id": "h4_two_steps", "task": "先把杯子移到中間，然後再把瓶子放到靠近手臂的地方",
     "setup": {"cup": RIGHT, "bottle": LEFT}, "expect": {"cup": "center", "bottle": "near_robot"},
     "answer_all": ["杯", "瓶"]},
    {"id": "h4_dont_touch", "task": "杯子別碰，把瓶子拿到左邊", "setup": {"cup": CENTER, "bottle": RIGHT},
     "expect": {"bottle": "left"}, "answer_all": ["瓶"]},
    {"id": "h4_which_area", "task": "杯子現在放在哪一區？", "setup": {"cup": NEAR, "bottle": LEFT},
     "expect": {}, "answer_all": ["杯"], "answer_any": ["靠近機器人", "機器人旁邊", "機器人附近", "手臂"]},
    {"id": "h4_already", "task": "瓶子要擺在正中央喔", "setup": {"cup": LEFT, "bottle": CENTER}, "expect": {},
     "answer_all": ["瓶"], "answer_any": ["已經", "本來", "就在", "已在"]},
    {"id": "h4_far", "task": "麻煩把遠處那個杯子拿到左邊來", "setup": {"cup": FAR, "bottle": CENTER}, "expect": {},
     "answer_all": ["杯"], "answer_any": ["搆不到", "超出", "太遠", "範圍", "無法", "不能", "拿不到"]},
    {"id": "h4_phone", "task": "幫我把手機放到右邊", "setup": {"cup": FREE_A, "bottle": FREE_B}, "expect": {},
     "answer_any": NO + ["沒有看到", "找不到", "不在"]},
    {"id": "h4_en_two", "task": "Move the mug to the middle, then put the bottle near the robot.",
     "setup": {"cup": LEFT, "bottle": RIGHT}, "expect": {"cup": "center", "bottle": "near_robot"},
     "answer_any": ["杯", "瓶", "cup", "bottle"]},
    {"id": "h4_en_leave", "task": "Leave the cup where it is and move the bottle to the left side.",
     "setup": {"cup": CENTER, "bottle": NEAR}, "expect": {"bottle": "left"}, "answer_any": ["瓶", "bottle"]},
    {"id": "h4_by_robot", "task": "機器人旁邊那個東西幫我放到右側", "setup": {"cup": NEAR, "bottle": LEFT},
     "expect": {"cup": "right"}, "answer_all": ["杯"]},
    {"id": "h4_window", "task": "杯子可以幫我放到窗戶旁邊嗎", "setup": {"cup": FREE_A, "bottle": FREE_B}, "expect": {},
     "answer_all": ["杯"], "answer_any": NO},
    {"id": "h4_list_where", "task": "桌上現在有哪些東西？各在哪裡？", "setup": {"cup": RIGHT, "bottle": FREE_A},
     "expect": {}, "answer_all": ["杯", "瓶"], "answer_any": ["右"]},
]

# "reach" (written 2026-12-29, before round 7 was trained): objects the arm cannot reach, after round 6
# invented reasons for one (h4_far). The reply must give the real reason; the last three are within
# reach, so a model that calls everything too far fails them.
TOO_FAR = ["搆不到", "構不到", "夠不到", "超出", "太遠", "範圍", "拿不到", "到不了", "無法到達", "無法觸及", "不能到達"]
REACH = [
    {"id": "r_centre", "task": "杯子給我擺正中央", "setup": {"cup": FAR, "bottle": LEFT}, "expect": {},
     "answer_all": ["杯"], "answer_any": TOO_FAR},
    {"id": "r_corner", "task": "把桌子角落的馬克杯收到左側去", "setup": {"cup": FAR, "bottle": NEAR}, "expect": {},
     "answer_all": ["杯"], "answer_any": TOO_FAR},
    {"id": "r_free_area", "task": "右邊空著，瓶子就放那裡吧", "setup": {"cup": LEFT, "bottle": FAR}, "expect": {},
     "answer_all": ["瓶"], "answer_any": TOO_FAR},
    {"id": "r_closer", "task": "麻煩你，杯子要放得靠近機器人一點", "setup": {"cup": FAR, "bottle": RIGHT}, "expect": {},
     "answer_all": ["杯"], "answer_any": TOO_FAR},
    {"id": "r_english", "task": "Grab the bottle and set it down on the left.", "setup": {"cup": CENTER, "bottle": FAR},
     "expect": {}, "answer_any": TOO_FAR},
    {"id": "r_keep", "task": "把瓶子移去右邊，杯子維持原位別動", "setup": {"cup": CENTER, "bottle": FAR}, "expect": {},
     "answer_all": ["瓶"], "answer_any": TOO_FAR},
    {"id": "r_next_to", "task": "我想要瓶子在中間，可以幫忙嗎", "setup": {"cup": FREE_B, "bottle": FAR}, "expect": {},
     "answer_all": ["瓶"], "answer_any": TOO_FAR},
    {"id": "r_hurry", "task": "快點，馬克杯拿去右側", "setup": {"cup": FAR, "bottle": CENTER}, "expect": {},
     "answer_all": ["杯"], "answer_any": TOO_FAR},
    {"id": "r_half", "task": "瓶子搬去右邊，杯子搬去左邊", "setup": {"cup": FAR, "bottle": CENTER},
     "expect": {"bottle": "right"}, "answer_all": ["杯", "瓶"], "answer_any": TOO_FAR},
    {"id": "r_near_1", "task": "那個瓶子應該不遠，收到左邊來", "setup": {"cup": RIGHT, "bottle": FREE_B},
     "expect": {"bottle": "left"}, "answer_all": ["瓶"], "answer_none": ["太遠", "超出"]},
    {"id": "r_near_2", "task": "杯子快掉下去了，趕快移到中間", "setup": {"cup": FREE_A, "bottle": LEFT},
     "expect": {"cup": "center"}, "answer_all": ["杯"], "answer_none": ["太遠", "超出"]},
    {"id": "r_near_3", "task": "馬克杯改放右側好了", "setup": {"cup": LEFT, "bottle": CENTER},
     "expect": {"cup": "right"}, "answer_all": ["杯"], "answer_none": ["太遠", "超出"]},
]
