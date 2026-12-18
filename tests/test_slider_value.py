"""`set_value` moves a slider to a number (UI Automation's RangeValue): no drag, read back."""

from tests.test_controls import Window, controls

from pyxi.screen.control import Aim, Live, _number

SLIDER = frozenset({"RangeValue"})


class SliderWindow(Window):
    def __init__(self, *found, snap=None, **how):
        super().__init__(*found, **how)
        self.snap = snap

    def set_range(self, live, number):
        self.did.append((live.name, f"range {number:g}"))
        if "value" not in self.dead:
            live.value = _number(self.snap(number) if self.snap else number)


def slider_controls(*found, **how):
    from pyxi.screen.control import Controls

    window = SliderWindow(*found, **how)
    return Controls(backend=window), window


def test_a_slider_is_moved_to_the_number_and_read_back():
    c, w = slider_controls(Live("Exposure", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="0"))
    out = c.set_value(Aim(1, "Exposure"), "+0.5")
    assert out.ok and out.sure and out.now == "0.5"
    assert w.did == [("Exposure", "range 0.5")]


def test_a_percent_or_a_comma_is_still_the_number():
    c, _ = slider_controls(Live("Zoom", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="100"))
    assert c.set_value(Aim(1, "Zoom"), "150%").now == "150"
    c, _ = slider_controls(Live("Gamma", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="1"))
    assert c.set_value(Aim(1, "Gamma"), "1,2").now == "1.2"


def test_words_are_not_put_into_a_slider():
    c, w = slider_controls(Live("Volume", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="40"))
    assert c.set_value(Aim(1, "Volume"), "louder").why == "no way"
    assert w.did == []


def test_a_slider_that_snaps_says_where_it_landed():
    c, _ = slider_controls(
        Live("Brightness", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="50"), snap=lambda n: round(n / 5) * 5
    )
    out = c.set_value(Aim(1, "Brightness"), "53")
    assert not out.ok and out.why == "did not take" and out.now == "55"


def test_a_slider_that_cannot_be_moved_is_left_alone():
    c, w = slider_controls(Live("Level", "Slider", (0, 0, 200, 20), patterns=SLIDER, value="3", read_only=True))
    assert c.set_value(Aim(1, "Level"), "5").why == "no way" and w.did == []


def test_a_text_field_is_set_as_before():
    c, _ = controls(Live("Name", "Edit", (0, 0, 200, 20), patterns=frozenset({"Value"}), value=""))
    assert c.set_value(Aim(1, "Name"), "Rosa").now == "Rosa"


def test_numbers_are_said_plainly():
    assert _number(0.5) == "0.5" and _number(25.0) == "25" and _number("-12") == "-12"
    assert _number(None) is None and _number("x") is None and _number(float("nan")) is None
