"""nidaqmx.constants, as much of it as Newt uses."""
import enum


class AcquisitionType(enum.Enum):
    FINITE = 10178
    CONTINUOUS = 10123


class TerminalConfiguration(enum.Enum):
    RSE = 10083
    DIFF = 10106
