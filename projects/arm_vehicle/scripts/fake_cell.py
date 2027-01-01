"""The coordinator (carry.Cell) with an arm, a vehicle, cameras and a scale that only exist in memory: for the tests and for
grading the language side without Gazebo (eval_orders.py). Needs ROS 2 only because carry.py imports it; starts nothing."""
from carry import Cell
from site_data import Site
from robot_agent.vehicle_tools import FakeVehicle

TRAY_IN_ARM_FRAME = (0.12, -0.62)


class Arm:
    """What the coordinator may ask of the arm; notes when it was moved, and where the vehicle was then"""

    def __init__(self, world):
        self.world, self.busy, self.works, self.boxes, self.moves, self.stopped = world, False, True, [], [], 0
        self.arm = self            # ArmSide.arm.process
        self.process = None
        self.during = lambda: None
        self.open, self.homes, self.comes_home = True, 0, True

    def out_of_the_way(self):
        return not self.busy

    def vehicle_is_at(self, pose):
        self.boxes.append(pose)
        return True

    def reaches(self, x, y):
        return 0.25 <= (x * x + y * y) ** 0.5 <= 0.80

    def halt(self):
        self.stopped += 1

    def gripper_open(self):
        return self.open

    def let_go(self):
        self.open = True
        return True

    def go_home(self):
        self.homes += 1
        return self.comes_home

    def may_move(self, yes):
        pass

    def move(self, thing, start, end, others):
        assert self.world.vehicle.moving_to is None, 'the arm moved while the vehicle was driving'
        assert self.boxes[-1] is not None, 'MoveIt did not know where the vehicle stands'
        self.process = 'running'
        self.during()
        self.process = None
        self.moves.append((thing, end))
        if self.works:
            self.world.where[thing] = ('tray' if end[1] < 0 else 'table', end)
        return True, 'ok'          # always says it worked: only the cameras know


class World:
    """Where things are; also what the cameras see"""

    def __init__(self):
        self.where = {'bottle': ('table', (0.38, 0.62)), 'cup': ('table', (0.95, 1.1))}

    def look(self, camera, save=None):
        return {n: (*xy, 0.9) for n, (c, xy) in self.where.items() if c == camera}


def make(at=None, on_tray=None):
    """A cell with the vehicle at a place (default: where the map begins), and maybe something on its tray already"""
    c, world = object.__new__(Cell), World()
    c.site = Site('cell')
    spot = next(((p.x, p.y, p.yaw) for p in c.site.places if p.id == at), (0.0, 0.0, 0.0))
    c.vehicle = world.vehicle = FakeVehicle(c.site.places, start=spot)
    c.eyes, c.arm, c.say, c.place = world, Arm(world), lambda s: None, {p.id: p.zh[0] for p in c.site.places}
    c.halted, c.hand_full, c.cargo, c.empty = False, False, on_tray, c.site.robot['tray_weighs']
    c.weight = lambda: c.empty + 2.0 * sum(where == 'tray' for where, _ in list(world.where.values()))
    if on_tray:               # and the other one in the far corner, so that every area of the table is free
        world.where = {n: ('tray', TRAY_IN_ARM_FRAME) if n == on_tray else ('table', (0.95, 1.1)) for n in world.where}
    drive = c.vehicle.drive

    def checked(place):
        assert not c.arm.busy and c.arm.boxes[-1] is None, 'drove off while the arm was there, or MoveIt still sees a vehicle'
        return drive(place)
    c.vehicle.drive = checked
    return c
