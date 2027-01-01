"""Numbers about the arm and the vehicle next to it; tests/test_data.py compares them with the arm's own project."""
ON_TABLE = {'left': '桌上的左邊', 'right': '桌上的右邊', 'center': '桌上的中間', 'near_robot': '桌上靠近機器人的地方'}      # for the user
ARM = 'arm'                   # the id of the vehicle's stop at the arm
READY = dict(zip(('joint_1', 'joint_2', 'joint_3', 'joint_4', 'joint_5', 'joint_6'), (1.1, 0.0, 1.5708, 0.0, 1.5708, 0.0)))
FINGER, OPEN = 'left_finger_joint', 0.0      # the joint that tells how far the gripper is open, and its value when it is
REACH = (0.25, 0.80)          # m from the arm's foot; 0.80 is the limit of the arm's own project, 0.85 the computed one
VEHICLE = (0.50, 0.42, 0.69)  # m; 1 cm lower than the tray, so that what stands on it does not touch the box
# Every joint of this arm may turn a full circle both ways, so one and the same pose has very many joint values, most of them
# the long way round or with the arm bent over backwards. MoveIt often picked one it could not reach (to the tray 6 of 8 plans
# failed). Only the normal posture is left: shoulder forward, elbow up, gripper down.
JOINTS = {'joint_1': (-2.8, 2.8), 'joint_2': (-1.0, 2.0), 'joint_3': (0.0, 2.7), 'joint_4': (-3.0, 1.6), 'joint_5': (0.1, 3.0),
          'joint_6': (-2.0, 4.2)}
