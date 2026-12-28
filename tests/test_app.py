"""The dashboard renders on the demo listener, and its controls work, without exceptions."""
import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = "../app/streamlit_app.py"   # relative to this file


@pytest.fixture(scope="module")
def at():
    return st_testing.AppTest.from_file(APP, default_timeout=300).run()


def test_renders_demo(at):
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Effective number of artists" in text and "Your busiest hour" in text


@pytest.mark.parametrize("key,value", [("dim", "Genres"), ("dim", "Tracks"), ("weight_by", "Minutes"),
                                       ("div_by", "genre"), ("div_measure", "evenness"), ("div_freq", "Q"),
                                       ("div_raw", True), ("tz", "Asia/Seoul"), ("min_sec", 0)])
def test_controls(key, value):
    at = st_testing.AppTest.from_file(APP, default_timeout=300).run()
    at.get_by_key(key).set_value(value).run()
    assert not at.exception, at.exception


def test_upload_mode_waits_for_files():
    at = st_testing.AppTest.from_file(APP, default_timeout=300).run()
    at.get_by_key("source").set_value("Your Spotify data").run()
    assert not at.exception
    assert any("Upload your files above" in i.value for i in at.info)
