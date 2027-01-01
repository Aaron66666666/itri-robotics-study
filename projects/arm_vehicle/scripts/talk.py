#!/usr/bin/env python3
"""ai-agent/run_vehicle.py for the cell with the arm: the same program, with two tools more (scripts/talk.sh starts it).

  talk.py [options of run_vehicle.py] ["把瓶子送到貨架" ...]
"""
import re
import sys
import threading

from arm_numbers import ON_TABLE
from carry import Cell, Trouble
from carry_tools import CELL_PROMPT, CellSession, Machines, area_id, cell_policy, cell_tools, report
import run_vehicle


LET_GO, LOOKED = ('放開', '鬆開', '打開夾爪'), ('看過了', '好了', '可以了')


# What the model reads when something is refused, and what the user reads
REASONS = {'did not ask to take': '使用者沒有說要把車上的東西拿下來', 'go_to only drives': '要送東西，但是車上是空的', 'did not ask for': '使用者沒有說要送這個東西', 'the arm cannot handle': '手臂不會拿這個東西',
           "is on the arm's table": '桌子不是車子能去的地方，要用卸貨', 'is not a place the user named': '使用者沒有說要送到那裡，或清單上沒有這個地方',
           'was already done or tried': '這件事剛剛做過了', 'the order is finished': '這件事剛剛做過了', 'did not name the area': '使用者沒有說要放在那一區',
           'one command is one order': '一句話只做一件事，後面的要再說一次', 'the user said stop': '使用者已經喊停'}


class CellTalker(run_vehicle.Talker):
    """After 停 in the middle of an arm's move, the arm may be holding something: nothing moves until somebody has looked"""

    def hear(self, text):
        cell = self.session.cell
        if not cell.hand_full and not self.busy and text.strip() in LET_GO + LOOKED:
            return self.say('[程式] 手臂沒有停在半路，不用確認。可以直接說下一件事。')
        if not cell.hand_full or self.busy or not text.strip():
            return super().hear(text)
        if text.strip() in LET_GO:
            todo, done = cell.let_go, '夾爪打開了。東西拿走之後打「看過了」，手臂會回到等待的位置。'
        elif text.strip() in LOOKED:
            todo, done = cell.looked_at, '手臂回到等待的位置了，可以繼續。'
        else:
            return self.say('[程式] 手臂上次停在半路，可能還夾著東西。先扶好它，打「放開」，夾爪會打開。'
                            '東西拿走之後打「看過了」，手臂會回到等待的位置。')
        self.worker = threading.Thread(target=self._free, args=(todo, done), daemon=True)      # so that 停 is still heard
        self.worker.start()

    def _show(self, kind, data):
        known = next((zh for en, zh in REASONS.items() if en in data.get('reason', '')), None)
        args = data.get('arguments', {})
        if kind == 'policy_refused' and known:
            return self.say('[安全規則] 不准做：' + known)
        if kind == 'tool_call' and data['name'] == 'deliver':
            thing = self.session.thing(args.get('object'))
            return self.say(f"[模型] 要把{self.session.cell.zh(thing) if thing else args.get('object')}送到{args.get('place')}")
        if kind == 'tool_call' and data['name'] == 'unload':
            area = area_id(args.get('area'))
            return self.say(f"[模型] 要把車上的東西放到{ON_TABLE.get(area) or '桌上的' + str(args.get('area'))}")
        super()._show(kind, data)

    def _free(self, todo, done):
        try:
            todo()
            self.say('[程式] ' + done)
        except Trouble as e:
            self.say(f'[程式] {e}')


class Report(run_vehicle.FactCheck):
    """What the user reads about an order comes from what was really done"""

    def __call__(self, answer):
        text, wrong = super().__call__(answer)
        written = report(self.session, text, self.begin)
        # the vehicle's own check knows no deliveries: it calls a true answer wrong, and the user would read that
        return written, wrong if written == text else []

    def __init__(self, task, session):
        super().__init__(task, session)
        self.begin = len(session.orders)


def use(make_cell):
    """run_vehicle works with arm and vehicle instead of a vehicle. make_cell is called when run_vehicle asks for its vehicle"""
    def make_vehicle(kind):
        cell = make_cell()
        run_vehicle.VehicleSession = lambda vehicle: CellSession(cell, Trouble)
        return Machines(cell, Trouble)
    run_vehicle.make_vehicle = make_vehicle
    run_vehicle.build_vehicle_tools, run_vehicle.vehicle_policy = cell_tools, cell_policy
    run_vehicle.VEHICLE_SYSTEM_PROMPT, run_vehicle.FactCheck, run_vehicle.Talker = CELL_PROMPT, Report, CellTalker


def real_cell():
    """The machines in Gazebo; or why not, in Chinese (run_vehicle shows it and ends)"""
    try:
        cell = Cell()
    except RuntimeError as e:
        why = str(e).replace('projects/factory_scene/', 'projects/arm_vehicle/')
        raise RuntimeError(why if re.search('[一-鿿]', why) else '手臂旁邊的相機沒有啟動，請看 projects/arm_vehicle/scripts/start.sh 有沒有錯誤') from e
    print('手臂會拿杯子和瓶子。例如：「把瓶子送到貨架」「東西拿回來，放到桌子右邊」。', flush=True)
    return cell


def main():
    use(real_cell)
    return run_vehicle.main()


if __name__ == '__main__':
    sys.exit(main())
