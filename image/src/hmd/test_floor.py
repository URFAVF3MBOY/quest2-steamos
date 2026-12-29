import struct

import pytest

import floor


def test_lowest_across_hands_and_tracking_loss(monkeypatch):
    monkeypatch.setattr(floor, "vertices", lambda hand: [(0, -.04, 0)])
    sweep = floor.Sweep()
    for left, right in [(1, .8), (.5, .8), (.5, .3), (.9, .3), (.9, -.4), (1, 1)]:
        sweep.update(1.6, {"left": (left, (1, 0, 0, 0)), "right": (right, (1, 0, 0, 0))})
    sweep.update(1.6, {})
    assert sweep.low == 260  # right hand, ignoring a single bad frame
    for _ in range(2):
        sweep.update(1.6, {"left": (.04, (1, 0, 0, 0))})
    assert sweep.low == 0
    assert floor.Sweep().low is None


@pytest.mark.parametrize("slot", [8, 136])
def test_confirm_requires_release_and_new_press(slot):
    sweep = floor.Sweep()
    data = bytearray(264)
    for counter, trigger, expected in [(1, 1, False), (2, 0, False), (2, 1, False),
                                       (3, .45, False), (4, .9, True), (5, 1, False)]:
        struct.pack_into("<d56xd", data, slot, counter, trigger)
        assert sweep.pressed(data) is expected


def test_grid_matches_controller_in_corrected_space():
    # Rotate the tip down; a previous calibration is already in the driver.
    y = floor.bottom(.4, (.5**.5, .5**.5, 0, 0), [(0, -.04, 0), (0, 0, .15)])
    pose = floor.grid_pose(round(y*1000), 683, 1, -2)
    assert pose[7] == pytest.approx(-.433)
    assert (pose[3], pose[11]) == (1, -2)


def test_stale_pose_cannot_lower_floor():
    data = bytearray(512)
    data[96:100] = b"META"
    struct.pack_into("<3d", data, 72, 2, 1.7, -3)
    struct.pack_into("<d", data, 104, 10)
    assert floor.sample(data, 10.01) == (1.7, {}, (2, -3))
    with pytest.raises(ValueError):
        floor.sample(data, 11)
