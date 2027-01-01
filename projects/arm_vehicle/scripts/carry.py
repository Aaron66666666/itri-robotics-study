"""The coordinator: who does what, in which order, and what has to be true before the next step.

One machine at a time is allowed to move near the other:
  the arm moves only while the vehicle stands at the arm and does not move
  the vehicle moves only while the arm is back in its waiting position
and nothing is taken for granted: after every step of the arm a camera looks whether the thing really is where it should
be, and while the vehicle drives, the scale under its tray notices when the thing is gone.
All of this is code; the language model only says what to carry and where to.
"""
from collections import deque
import math
import statistics
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE / 'scripts'), str(HERE.parent / 'any_site/scripts')]
from arm_numbers import ARM, ON_TABLE  # noqa: E402
from arm_side import OBJECTS, ArmSide  # noqa: E402
from eyes import Eyes  # noqa: E402
from site_data import Site, to_map  # noqa: E402
from robot_agent.arm_tools import free_spot  # noqa: E402
from robot_agent.nav2_vehicle import Nav2Vehicle  # noqa: E402
from robot_agent.vehicle_report import in_chinese  # noqa: E402
from geometry_msgs.msg import WrenchStamped  # noqa: E402
import rclpy  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402

SCALE = '/vehicle_blue/tray_load'
FELT = 0.7                    # N, about 70 g: more than this on the tray is a thing (the cup weighs 150 g, the bottle 200 g)
ON_TARGET = 0.04              # m: camera (about 1.5 cm) and putting down (about 1 cm) together


class Trouble(RuntimeError):
    """Something is not as it must be; the text says what, in Chinese, for the user"""


class Cell:
    def __init__(self, say=print):
        self.site, self.say = Site('cell'), say
        self.vehicle = Nav2Vehicle(self.site.places, ready_timeout=90)       # first: it starts rclpy so that Ctrl+C still brakes
        self.eyes, self.node = Eyes(), rclpy.create_node('arm_and_vehicle')
        self.arm = ArmSide(self.node)
        self.forces = deque(maxlen=10)          # half a second
        self.node.create_subscription(WrenchStamped, SCALE, lambda m: self.forces.append(
            (m.header.stamp.sec + m.header.stamp.nanosec / 1e9, abs(m.wrench.force.z))), 10)
        self.empty = self.site.robot['tray_weighs']
        self.cargo = None                       # the name of what was loaded last, only for what the user reads
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        self.thread = threading.Thread(target=self.executor.spin, daemon=True)
        self.thread.start()
        self.place = {p.id: p.zh[0] for p in self.site.places}
        self.halted = False           # the user said stop: no step starts before resume()
        self.hand_full = False        # stopped in the middle of an arm's move: somebody has to look first

    def close(self):
        """At the end of the program. This thread first: ROS 2 must not be ended while it is still inside it"""
        self.executor.shutdown()
        self.thread.join(2.0)
        self.node.destroy_node()
        self.vehicle.close()

    @staticmethod
    def zh(thing):
        return OBJECTS[thing][2][0] if thing in OBJECTS else thing

    # ---------- what is true right now ----------
    def see(self, camera):
        """What the camera over the 'table' or the 'tray' sees: {thing: (x, y, how sure)}"""
        try:
            return self.eyes.look(camera)
        except (RuntimeError, OSError) as e:
            raise Trouble(f"{'手臂桌子' if camera == 'table' else '車子'}上方的相機沒有回應") from e

    def clock(self):
        """The clock the scale's messages are stamped with: the simulation's, on a real vehicle the real one. Not time.time(): in WSL it
        jumps forward by 1.9 s every 34 s, and for a moment every reading looked too old"""
        return self.vehicle.node.get_clock().now().nanoseconds / 1e9

    def vehicle_in_arm_frame(self):
        """Where the vehicle thinks it is, seen from the arm's foot"""
        return to_map(*self.vehicle.pose(), self.site.arm_foot)

    def stands_still(self, seconds=0.6, tries=7):
        """Waits a little if need be: after it stopped, its own idea of where it is still moves by up to 2 cm for a second"""
        for _ in range(tries):
            if self.vehicle.moving_to:
                return False
            before = self.vehicle.pose()
            time.sleep(seconds)
            if math.dist(before[:2], self.vehicle.pose()[:2]) < 0.005:
                return True
        return False

    def at_arm(self):
        p = self.vehicle.places[ARM]
        x, y, yaw = self.vehicle.pose()
        return math.dist((x, y), (p.x, p.y)) < 0.25 and abs(math.remainder(yaw - p.yaw, 2 * math.pi)) < math.radians(20)

    def weight(self):
        """What the scale under the tray says, N"""
        now = [f for t, f in list(self.forces) if self.clock() - t < 1.0]
        if not now:
            raise Trouble('車上的重量感測器沒有回應')
        return statistics.median(now)          # not the mean: when the vehicle jolts, a single reading is off by 5 N

    def feels_cargo(self):
        return self.weight() - self.empty > FELT

    def _watch_cargo(self, arrived, alarm):
        """While the vehicle drives: stop it as soon as the thing is gone, or nobody can tell any more"""
        gone = 0
        while not arrived.is_set():
            try:
                there = self.feels_cargo()
            except Trouble:
                there = False
            gone = 0 if there else gone + 1
            if gone >= 3:
                alarm.set()
                self.vehicle.stop()
                return
            time.sleep(0.2)

    def wait_for_arm(self, seconds=20):
        end = time.monotonic() + seconds
        while not self.arm.out_of_the_way():
            if time.monotonic() > end:
                raise Trouble('手臂沒有回到等待的位置，車子不能開')
            time.sleep(0.1)

    # ---------- stop ----------
    def halt(self):
        """Both machines stop where they are, and no further step of this order begins. From any thread."""
        self.halted = True
        self.hand_full |= self.arm.arm.process is not None
        self.vehicle.halt()
        self.arm.halt()

    def stop(self):
        """The model's stop, or the end of the program: what moves stops, but the next step may begin"""
        self.halt() if self.arm.arm.process else self.vehicle.stop()

    def resume(self):
        """A new order may begin. Not after the arm was stopped in the middle of a move: it may be holding something."""
        if self.hand_full:
            raise Trouble('手臂上次停在半路，可能還夾著東西，要先有人看過')
        self.halted = False
        self.arm.may_move(True)
        self.vehicle.resume()

    def let_go(self):
        """Somebody holds the thing: open the gripper where the arm stopped"""
        self.arm.may_move(True)
        if not self.arm.let_go():
            raise Trouble('夾爪打不開')

    def looked_at(self):
        """Somebody has looked at the arm and taken away what it held: back to its waiting position"""
        if not self.arm.gripper_open():        # else it would carry the thing along, and drop it when the next order begins
            raise Trouble('夾爪還關著，可能夾著東西。請先扶好，打「放開」')
        self.arm.may_move(True)
        if not self.arm.go_home():
            raise Trouble('手臂回不到等待的位置')
        self.hand_full = False

    def not_halted(self):
        if self.halted:
            raise Trouble('使用者喊停，已經停下')

    # ---------- the steps ----------
    def go(self, place):
        """(arrived, message) as the vehicle itself answers. Every drive goes through here, the model's plain go_to as well."""
        self.wait_for_arm()
        self.arm.vehicle_is_at(None)
        loaded, what = self.feels_cargo(), self.zh(self.cargo) if self.cargo else '載的東西'      # taken at the last stop: no alarm
        for _ in range(3):
            arrived, alarm = threading.Event(), threading.Event()
            watch = threading.Thread(target=self._watch_cargo, args=(arrived, alarm), daemon=True)
            if loaded:
                watch.start()
            try:
                ok, message = self.vehicle.drive(place)
            finally:
                arrived.set()
            if not loaded or self.halted:
                return ok, message
            watch.join(5)                          # else its stop could reach the next drive
            if not self.feels_cargo():
                raise Trouble(f'{what}不在車上了，' + (f'到{self.place[place.id]}才發現' if ok else '車子在半路停下來'))
            if ok or not alarm.is_set():
                return ok, message
            self.say(f'[車子] 重量感測器的數字跳了一下，停下來看：{what}還在車上，繼續開')
        return False, '重量感測器的數字一直在跳，不能確定東西還在不在'

    def drive(self, place):
        self.not_halted()
        ok, message = self.go(self.vehicle.places[place])
        self.not_halted()
        if not ok:
            raise Trouble(f'車子沒有開到{self.place[place]}：{in_chinese(message)}')
        self.say(f'[車子] 到了{self.place[place]}')

    def come_to_arm(self):
        self.not_halted()
        if not (self.at_arm() and self.stands_still()):
            self.drive(ARM)
        if not (self.at_arm() and self.stands_still()):
            raise Trouble('車子沒有停好在手臂旁邊')
        if not self.arm.vehicle_is_at(self.vehicle_in_arm_frame()):
            raise Trouble('手臂的規劃程式沒有回應')

    def move(self, thing, start, end, others):
        self.not_halted()          # said while a camera was looking
        ok, message = self.arm.move(thing, start, end, others)
        self.not_halted()
        if not ok:
            self.say(f'[手臂] 程式的訊息：{message}')
            raise Trouble(f'手臂沒有做完，{self.zh(thing)}可能掉了，請看一下')

    def load(self, thing):
        """From the table onto the tray"""
        self.come_to_arm()
        on_tray = self.see('tray')
        if set(on_tray) == {thing} and self.feels_cargo():           # somebody has put it there already
            self.cargo = thing
            return self.say(f'[手臂] {self.zh(thing)}本來就在車上')
        if on_tray:
            raise Trouble(f'車上已經有東西：{"、".join(map(self.zh, on_tray))}')
        on_table = self.see('table')
        if thing not in on_table:
            raise Trouble(f'手臂的桌上沒有{self.zh(thing)}')
        if self.feels_cargo():
            raise Trouble('車上有東西，相機沒看到，但是有重量')
        x, y, _ = self.vehicle_in_arm_frame()
        if not self.arm.reaches(x, y):
            raise Trouble(f'車子停得離手臂 {math.hypot(x, y):.2f} 公尺，手臂搆不到')
        self.move(thing, on_table[thing][:2], (round(x, 3), round(y, 3)), [(n, *p[:2]) for n, p in on_table.items() if n != thing])
        seen = self.see('tray').get(thing)
        if not seen:
            raise Trouble(f'相機沒有看到{self.zh(thing)}在車上，沒有放好')
        if math.dist(seen[:2], (x, y)) > ON_TARGET + 0.03:       # the target comes from the vehicle's own position, a few cm off
            raise Trouble(f'{self.zh(thing)}放偏了 {100 * math.dist(seen[:2], (x, y)):.0f} 公分')
        if not self.feels_cargo():
            raise Trouble(f'相機看到{self.zh(thing)}在車上，但是重量沒有增加')
        self.cargo = thing
        self.say(f'[手臂] {self.zh(thing)}已經在車上，相機看到了，重量也對')

    def unload(self, thing, area):
        """From the tray onto the table"""
        self.come_to_arm()
        seen = self.see('tray').get(thing)
        if not seen:
            raise Trouble(f'車上沒有看到{self.zh(thing)}')
        if not self.arm.reaches(*seen[:2]):
            raise Trouble(f'{self.zh(thing)}離手臂 {math.hypot(*seen[:2]):.2f} 公尺，手臂搆不到')
        others = [(n, *p[:2]) for n, p in self.see('table').items() if n != thing]
        spot = free_spot(area, [(x, y) for _, x, y in others])
        if spot is None:
            raise Trouble(f'{ON_TABLE[area]}放不下')
        self.cargo = None
        self.move(thing, seen[:2], spot, others)
        now = self.see('table').get(thing)
        if not now:
            raise Trouble(f'相機沒有看到{self.zh(thing)}在桌上，沒有放好')
        if math.dist(now[:2], spot) > ON_TARGET:
            raise Trouble(f'{self.zh(thing)}放偏了 {100 * math.dist(now[:2], spot):.0f} 公分')
        self.say(f'[手臂] {self.zh(thing)}放到{ON_TABLE[area]}了，相機看到了')
        return spot

    def deliver(self, thing, place):
        """Load it and bring it there. The thing stays on the tray for somebody to take."""
        if not (self.cargo == thing and self.feels_cargo()):        # else it is on the tray already
            self.load(thing)
        self.drive(place)

    def fetch_back(self, thing, area):
        """Bring what is on the tray back to the arm and put it on the table; returns what it was. thing None: whatever is there"""
        self.come_to_arm()
        if thing is None:
            on_tray = self.see('tray')
            if len(on_tray) != 1:
                raise Trouble('車上沒有看到東西' if not on_tray else f'車上不只一樣東西：{"、".join(map(self.zh, on_tray))}')
            thing = next(iter(on_tray))
        self.unload(thing, area)
        return thing
