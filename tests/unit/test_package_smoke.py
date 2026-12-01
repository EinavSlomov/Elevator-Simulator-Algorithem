import sys


def test_python_version_floor() -> None:
    assert sys.version_info >= (3, 11)


def test_package_import_and_version() -> None:
    import elevator_sim
    import elevator_sim.core

    assert elevator_sim.__version__ == "0.1.0"
    assert elevator_sim.core is not None
