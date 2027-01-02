"""The vehicle of a site: ai-agent's Nav2Vehicle, plus what the small robot needs because it turns on the spot."""
import math

from site_data import Site  # noqa: F401  (puts ai-agent on the path)
from robot_agent.nav2_vehicle import Nav2Vehicle
from robot_agent.vehicle_tools import BLOCKED_ON_THE_WAY, NO_PATH

IN_PLACE, TURNED = 0.15, 0.20       # m and rad. Nav2 itself asks for 0.08 and 0.15, but turning can move it on by 3 cm; 0.25 m is too far


class SiteVehicle(Nav2Vehicle):
    """Nav2 can give up although the vehicle stands in its place (once in about 200 drives, 2027-01-02). Two parts of it
    decide whether it is there: the one that then turns on the spot remembers its yes and drives no further; the other
    one looks a moment later, when the position may just have been corrected to 1 cm too far, and waits 15 s for it to
    come closer. To the user that read "the way is blocked"."""

    def drive(self, place):
        ok, message = super().drive(place)
        if message in (BLOCKED_ON_THE_WAY, NO_PATH) and not self.halted and not self._stop.is_set() and self.in_place(place):
            self.trips.append(place.id)
            return True, 'ok'
        return ok, message

    def in_place(self, place):
        x, y, yaw = self.pose()
        return math.dist((x, y), (place.x, place.y)) <= IN_PLACE and abs(math.remainder(yaw - place.yaw, 2 * math.pi)) <= TURNED
